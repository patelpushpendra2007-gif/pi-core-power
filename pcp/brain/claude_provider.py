"""Anthropic Claude Brain provider built on the official anthropic SDK."""

from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import anthropic

from pcp.brain.base import LLMProvider, LLMResponse, extract_thinking_and_answer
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
        client = self._get_client()
        target_model = model or self.config.default_model or "claude-sonnet-4-5"

        formatted: list[dict[str, str]] = []
        for msg in messages:
            role = msg.get("role", "user")
            if role not in ("user", "assistant"):
                role = "user"
            formatted.append({"role": role, "content": msg.get("content", "")})

        kwargs: dict[str, Any] = {
            "model": target_model,
            "max_tokens": max_tokens or self.config.max_tokens,
            "temperature": self.config.temperature if temperature is None else temperature,
            "messages": formatted,
        }
        if system_prompt:
            kwargs["system"] = system_prompt
        if extended_thinking:
            kwargs["thinking"] = {"type": "adaptive", "display": "omitted"}
            kwargs.pop("temperature", None)

        resp = await client.messages.create(**kwargs)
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
            model=target_model,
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
            max_tokens=self.config.max_tokens,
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
