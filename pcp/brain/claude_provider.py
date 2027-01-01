"""Anthropic Claude Brain provider built on the official anthropic SDK."""

from __future__ import annotations

import base64
import mimetypes
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import anthropic

from pcp.brain.base import LLMProvider, LLMResponse, extract_thinking_and_answer, reasoning_effort
from pcp.config.loader import ProviderConfig


class ClaudeProvider(LLMProvider):
    """Anthropic Claude text + vision provider."""

    provider_name = "claude"

    def __init__(self, config: ProviderConfig) -> None:
        self.config = config
        self._client: Any = None

    def is_configured(self) -> bool:
        return bool(self.config.enabled and self.config.resolve_api_key())

    def _get_client(self) -> Any:
        api_key = self.config.resolve_api_key()
        if not api_key:
            raise RuntimeError(f"Missing API key in env var '{self.config.api_key_env}' for Claude.")
        if self._client is None:
            import anthropic

            self._client = anthropic.AsyncAnthropic(
                api_key=api_key,
                timeout=float(self.config.timeout_seconds),
            )
        return self._client

    async def generate(
        self,
        messages: list[dict[str, str]],
        system_prompt: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
        extended_thinking: bool = False,
    ) -> LLMResponse:
        return await self._request(messages, system_prompt, max_tokens, model, extended_thinking, None)

    async def generate_stream(
        self,
        messages: list[dict[str, str]],
        on_token: Callable[[str], Awaitable[None]],
        system_prompt: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
        extended_thinking: bool = False,
    ) -> LLMResponse:
        return await self._request(messages, system_prompt, max_tokens, model, extended_thinking, on_token)

    async def list_models(self) -> list[str]:
        return [item.id async for item in self._get_client().models.list()]

    async def _request(
        self,
        messages: list[dict[str, str]],
        system_prompt: str,
        max_tokens: int | None,
        model: str | None,
        extended_thinking: bool,
        on_text: Callable[[str], Awaitable[None]] | None,
    ) -> LLMResponse:
        client = self._get_client()
        target_model = model or self.config.default_model or "claude-opus-5-6"

        formatted: list[dict[str, str]] = []
        for msg in messages:
            role = msg.get("role", "user")
            if role not in ("user", "assistant"):
                role = "user"
            formatted.append({"role": role, "content": msg.get("content", "")})

        kwargs: dict[str, Any] = {
            "model": target_model,
            # Thinking counts towards the limit, so a small one could leave no room for the answer.
            "max_tokens": max(max_tokens or self.config.max_tokens, 16_000),
            "messages": formatted,
        }
        if system_prompt:
            kwargs["system"] = system_prompt
        # Current Claude models choose their own thinking depth and reject temperature. Effort is the control.
        kwargs["thinking"] = {"type": "adaptive"}
        kwargs["output_config"] = {"effort": reasoning_effort(extended_thinking) or "medium"}
        api = client.messages
        if target_model.startswith(("claude-opus-5", "claude-fable-5", "claude-sonnet-5-")):
            # If a safety check declines the request, the API retries it on a suitable model by itself.
            api = client.beta.messages
            kwargs["betas"] = ["server-side-fallback-2026-07-01"]
            kwargs["fallbacks"] = "default"

        async with api.stream(**kwargs) as stream:
            if on_text is not None:
                async for text in stream.text_stream:
                    await on_text(text)
            resp = await stream.get_final_message()
        if resp.stop_reason == "refusal":
            raise RuntimeError("Claude declined this request for safety reasons.")
        raw_text = "".join(
            getattr(block, "text", "") for block in resp.content if getattr(block, "type", "") == "text"
        )
        thinking, answer = extract_thinking_and_answer(raw_text)
        usage: dict[str, int] = {}
        if getattr(resp, "usage", None):
            usage = {
                "input_tokens": int(getattr(resp.usage, "input_tokens", 0) or 0),
                "output_tokens": int(getattr(resp.usage, "output_tokens", 0) or 0),
            }
        return LLMResponse(
            content=answer or raw_text,
            thinking=thinking,
            provider=self.provider_name,
            model=str(getattr(resp, "model", "") or target_model),
            usage=usage,
        )

    async def analyze_image(
        self,
        image_path: str | Path,
        prompt: str,
        model: str | None = None,
    ) -> str:
        client = self._get_client()
        path = Path(image_path)
        mime_type, _ = mimetypes.guess_type(str(path))
        b64_data = base64.b64encode(path.read_bytes()).decode("ascii")
        target_model = model or self.config.vision_model or self.config.default_model

        resp = await client.messages.create(
            model=target_model,
            max_tokens=16_000,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": mime_type or "image/png",
                                "data": b64_data,
                            },
                        },
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
        )
        return "".join(
            getattr(block, "text", "") for block in resp.content if getattr(block, "type", "") == "text"
        ).strip()
