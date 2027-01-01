"""Brain Manager — model switching, role overrides, and resilient provider fallback."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from pcp.brain.base import BrainNotConfiguredError, ImageGenerationResult, LLMProvider, LLMResponse, note_model
from pcp.brain.claude_provider import ClaudeProvider
from pcp.brain.gemini_provider import GeminiProvider
from pcp.brain.openai_provider import OpenAIProvider
from pcp.config.loader import PCPConfig, ProviderConfig

logger = logging.getLogger(__name__)


class BrainManager:
    """Manages Gemini, Claude, OpenAI, and Local LLM providers with live model switching."""

    def __init__(self, config: PCPConfig) -> None:
        self.config = config
        self.providers: dict[str, LLMProvider] = {}
        self._init_providers()

    def _init_providers(self) -> None:
        p_cfg = self.config.models.providers
        if "gemini" in p_cfg:
            self.providers["gemini"] = GeminiProvider(p_cfg["gemini"])
        if "claude" in p_cfg:
            self.providers["claude"] = ClaudeProvider(p_cfg["claude"])
        if "openai" in p_cfg:
            self.providers["openai"] = OpenAIProvider(p_cfg["openai"], provider_name="openai")
        if "nvidia" in p_cfg:
            self.providers["nvidia"] = OpenAIProvider(p_cfg["nvidia"], provider_name="nvidia")
        if "kilo" in p_cfg:
            self.providers["kilo"] = OpenAIProvider(p_cfg["kilo"], provider_name="kilo")
        if "local" in p_cfg:
            self.providers["local"] = OpenAIProvider(p_cfg["local"], provider_name="local")

    def register_provider(self, name: str, provider: LLMProvider) -> None:
        """Register or replace a provider (useful for custom backends and tests)."""
        self.providers[name] = provider
        if name not in self.config.models.providers:
            self.config.models.providers[name] = ProviderConfig(
                enabled=True,
                default_model="custom",
                available_models=["custom"],
            )

    @property
    def active_provider_name(self) -> str:
        return self.config.models.active.provider

    @property
    def active_model_name(self) -> str:
        return self.config.models.active.model

    def has_configured_provider(self) -> bool:
        """Return True if at least one cloud API provider (or explicit custom provider) is configured."""
        return any(
            name != "local" and prov.is_configured()
            for name, prov in self.providers.items()
        )

    def has_active_provider(self) -> bool:
        """Like has_configured_provider, and true for a local model the owner chose."""
        active = self.providers.get(self.active_provider_name)
        return self.has_configured_provider() or bool(active and active.is_configured())

    def model_for_tier(self, tier: str) -> str | None:
        """The active provider's model for a tier, or the active model if it has no tiers."""
        config = self.config.models.providers.get(self.active_provider_name)
        return (config.tiers.get(tier) if config else None) or self.active_model_name

    @property
    def agent_model_name(self) -> str:
        """The model for CTF and coding runs. A model the owner picked wins over the 'agent' tier."""
        config = self.config.models.providers.get(self.active_provider_name)
        if config and self.active_model_name == config.default_model:
            return self.model_for_tier("agent")
        return self.active_model_name

    @property
    def reasoning_model_name(self) -> str:
        """The model for a single coding or maths answer. A model the owner picked wins over the 'reasoning' tier."""
        config = self.config.models.providers.get(self.active_provider_name)
        if config and self.active_model_name == config.default_model:
            return config.tiers.get("reasoning") or self.active_model_name
        return self.active_model_name

    def switch_preset(self, tier: str, persist: bool = True) -> dict[str, Any]:
        """Pick a tier. 'best' may also move to the first provider in the fallback order that has a key."""
        if tier not in {"best", "balanced", "fast"}:
            raise ValueError("Preset must be best, balanced or fast.")
        ready = [n for n in self._execution_order(self.active_provider_name) if self.providers[n].is_configured()]
        if tier == "best":
            ready = [n for n in self.config.models.fallback_order if n in ready] or ready
        name = ready[0] if ready else self.active_provider_name
        model = self.config.models.providers[name].tiers.get(tier)
        return self.switch_model(name, model, persist=persist)

    async def discover_models(self, provider: str) -> list[str]:
        """Ask a provider for its live model list and offer those models in the picker."""
        target = self.get_provider(provider)
        if not target.is_configured():
            raise ValueError(f"Add {self.config.models.providers[provider].api_key_env} first.")
        names = await target.list_models()
        known = self.config.models.providers[provider].available_models
        known += [name for name in names if name not in known]
        return names

    def get_provider(self, provider_name: str | None = None) -> LLMProvider:
        target = provider_name or self.active_provider_name
        if target not in self.providers:
            raise ValueError(f"Unknown LLM provider '{target}'. Available: {list(self.providers.keys())}")
        return self.providers[target]

    def get_provider_for_role(self, role: str) -> LLMProvider:
        override = self.config.models.role_overrides.get(role)
        if override and ":" in override:
            prov_name, _ = override.split(":", 1)
            if prov_name in self.providers and self.providers[prov_name].is_configured():
                return self.providers[prov_name]
        return self.get_provider()

    def get_model_for_role(self, role: str) -> str | None:
        override = self.config.models.role_overrides.get(role)
        if override and ":" in override:
            _, model_name = override.split(":", 1)
            return model_name
        return self.active_model_name

    def switch_model(self, provider: str, model: str | None = None, persist: bool = True) -> dict[str, Any]:
        """Switch active LLM provider and model at runtime and optionally persist to config/models.yaml."""
        provider_key = provider.strip().lower()
        if provider_key not in self.providers:
            raise ValueError(f"Provider '{provider}' not found. Valid options: {list(self.providers.keys())}")

        prov_cfg = self.config.models.providers[provider_key]
        chosen_model = model or prov_cfg.default_model
        if not chosen_model:
            raise ValueError(f"No model specified and no default_model set for '{provider_key}'.")

        self.config.models.active.provider = provider_key
        self.config.models.active.model = chosen_model
        if chosen_model not in prov_cfg.available_models:
            prov_cfg.available_models.append(chosen_model)

        result: dict[str, Any] = {"provider": provider_key, "model": chosen_model}
        if persist:
            try:
                self.config.save_models_config()
            except OSError:
                logger.warning("The model choice could not be saved, so it lasts until the next restart.")
                result["saved"] = False
        return result

    def list_status(self) -> dict[str, Any]:
        """Return active selection and configuration readiness for all providers."""
        status: dict[str, Any] = {}
        for name, prov in self.providers.items():
            cfg = self.config.models.providers.get(name, ProviderConfig())
            status[name] = {
                "configured": prov.is_configured(),
                "enabled": cfg.enabled,
                "default_model": cfg.default_model,
                "available_models": cfg.available_models,
                "tiers": cfg.tiers,
                "api_key_env": cfg.api_key_env,
            }
        return {
            "active": {
                "provider": self.active_provider_name,
                "model": self.active_model_name,
            },
            "providers": status,
        }

    def _execution_order(self, preferred_provider: str | None = None) -> list[str]:
        order: list[str] = []
        primary = preferred_provider or self.active_provider_name
        if primary in self.providers:
            order.append(primary)
        for name in self.config.models.fallback_order:
            if name in self.providers and name not in order:
                # Never silently try local Ollama unless explicitly chosen as active
                if name == "local" and primary != "local":
                    continue
                order.append(name)
        return order

    async def generate(
        self,
        messages: list[dict[str, str]],
        system_prompt: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
        role: str | None = None,
        preferred_provider: str | None = None,
        model: str | None = None,
        extended_thinking: bool = False,
    ) -> LLMResponse:
        """Generate completion using active provider with automatic fallback to configured providers."""
        if role and not preferred_provider and not model:
            override = self.config.models.role_overrides.get(role)
            if override and ":" in override:
                preferred_provider, model = override.split(":", 1)

        errors: list[str] = []
        provider_errors: list[Exception] = []
        for prov_name in self._execution_order(preferred_provider):
            prov = self.providers[prov_name]
            if not prov.is_configured():
                errors.append(f"{prov_name}: not configured")
                continue
            use_model = model if (model and prov_name == (preferred_provider or self.active_provider_name)) else (
                self.active_model_name if prov_name == self.active_provider_name else None
            )
            try:
                response = await prov.generate(
                    messages=messages,
                    system_prompt=system_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    model=use_model,
                    extended_thinking=extended_thinking,
                )
                return note_model(response)
            except Exception as exc:
                logger.exception("LLM provider %s failed", prov_name)
                errors.append(f"{prov_name}: {exc}")
                provider_errors.append(exc)

        if provider_errors:
            raise provider_errors[-1]
        raise BrainNotConfiguredError(
            "No configured/reachable LLM provider succeeded. Details: " + "; ".join(errors)
        )

    async def generate_stream(
        self,
        messages: list[dict[str, str]],
        on_token: Callable[[str], Awaitable[None]],
        system_prompt: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
        role: str | None = None,
        preferred_provider: str | None = None,
        model: str | None = None,
        extended_thinking: bool = False,
    ) -> LLMResponse:
        if role and not preferred_provider and not model:
            override = self.config.models.role_overrides.get(role)
            if override and ":" in override:
                preferred_provider, model = override.split(":", 1)

        errors: list[str] = []
        provider_errors: list[Exception] = []
        for prov_name in self._execution_order(preferred_provider):
            provider = self.providers[prov_name]
            if not provider.is_configured():
                errors.append(f"{prov_name}: not configured")
                continue
            use_model = model if (model and prov_name == (preferred_provider or self.active_provider_name)) else (
                self.active_model_name if prov_name == self.active_provider_name else None
            )
            emitted = False

            async def forward_token(token: str) -> None:
                nonlocal emitted
                emitted = True
                await on_token(token)

            try:
                response = await provider.generate_stream(
                    messages=messages,
                    on_token=forward_token,
                    system_prompt=system_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    model=use_model,
                    extended_thinking=extended_thinking,
                )
                return note_model(response)
            except Exception as exc:
                logger.exception("LLM provider %s failed while streaming", prov_name)
                if emitted:
                    raise
                errors.append(f"{prov_name}: {exc}")
                provider_errors.append(exc)

        if provider_errors:
            raise provider_errors[-1]
        raise BrainNotConfiguredError(
            "No configured/reachable LLM provider succeeded for streaming. Details: " + "; ".join(errors)
        )

    async def generate_json(
        self,
        messages: list[dict[str, str]],
        system_prompt: str = "",
        schema_hint: str = "",
        role: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        errors: list[str] = []
        provider_errors: list[Exception] = []
        for prov_name in self._execution_order():
            prov = self.providers[prov_name]
            if not prov.is_configured():
                errors.append(f"{prov_name}: not configured")
                continue
            use_model = (model or self.active_model_name) if prov_name == self.active_provider_name else None
            try:
                return await prov.generate_json(
                    messages=messages,
                    system_prompt=system_prompt,
                    schema_hint=schema_hint,
                    model=use_model,
                )
            except Exception as exc:
                logger.exception("LLM provider %s failed while generating JSON", prov_name)
                errors.append(f"{prov_name}: {exc}")
                provider_errors.append(exc)

        if provider_errors:
            raise provider_errors[-1]
        raise BrainNotConfiguredError(
            "No configured/reachable LLM provider succeeded for JSON output. Details: " + "; ".join(errors)
        )

    async def analyze_image(self, image_path: str | Path, prompt: str) -> str:
        errors: list[str] = []
        for prov_name in self._execution_order():
            prov = self.providers[prov_name]
            if not prov.is_configured():
                continue
            try:
                return await prov.analyze_image(image_path=image_path, prompt=prompt)
            except NotImplementedError:
                continue
            except Exception as exc:
                errors.append(f"{prov_name}: {exc}")
        raise BrainNotConfiguredError(
            "No configured vision provider succeeded. Details: " + ("; ".join(errors) or "no vision keys set")
        )

    async def generate_image(self, prompt: str, output_path: str | Path) -> ImageGenerationResult:
        errors: list[str] = []
        for prov_name in self._execution_order():
            prov = self.providers[prov_name]
            if not prov.is_configured():
                continue
            try:
                return await prov.generate_image(prompt=prompt, output_path=output_path)
            except NotImplementedError:
                continue
            except Exception as exc:
                errors.append(f"{prov_name}: {exc}")
        raise BrainNotConfiguredError(
            "No configured image-generation provider (Gemini or OpenAI) succeeded. Details: "
            + ("; ".join(errors) or "missing GEMINI_API_KEY / OPENAI_API_KEY")
        )
