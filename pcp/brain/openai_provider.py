"""OpenAI & OpenAI-compatible Local LLM Brain provider."""

from __future__ import annotations

import base64
import mimetypes
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import openai

from pcp.brain.base import (
    ImageGenerationResult,
    LLMProvider,
    LLMResponse,
    extract_thinking_and_answer,
)
from pcp.config.loader import ProviderConfig


class OpenAIProvider(LLMProvider):
    """OpenAI (and OpenAI-compatible local endpoint) provider."""

    def __init__(self, config: ProviderConfig, provider_name: str = "openai") -> None:
        self.config = config
        self.provider_name = provider_name
        self._client: Any = None

    def is_configured(self) -> bool:
        if not self.config.enabled:
            return False
        if self.provider_name == "local":
            # A hosted deployment has no Ollama of its own, so only an explicit address counts there.
            if os.getenv("VERCEL") and not os.getenv(self.config.base_url_env or "", ""):
                return False
            return bool(self.config.resolve_base_url())
        return bool(self.config.resolve_api_key())

    def _get_client(self) -> Any:
        api_key = self.config.resolve_api_key()
        base_url = self.config.resolve_base_url()
        if self.provider_name != "local" and not api_key:
            raise RuntimeError(f"Missing API key in env var '{self.config.api_key_env}' for {self.provider_name}.")
        if self._client is None:
            import openai

            kwargs: dict[str, Any] = {
                "api_key": api_key or "local-key",
                "timeout": float(self.config.timeout_seconds),
            }
            if base_url:
                kwargs["base_url"] = base_url
            self._client = openai.AsyncOpenAI(**kwargs)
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
        target_model = model or self.config.default_model or "gpt-6.2-sol"

        formatted: list[dict[str, str]] = []
        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})
        for msg in messages:
            role = msg.get("role", "user")
            if role not in ("user", "assistant", "system"):
                role = "user"
            formatted.append({"role": role, "content": msg.get("content", "")})

        request_kwargs: dict[str, Any] = {
            "model": target_model,
            "messages": formatted,  # type: ignore[arg-type]
            **self._limits(temperature, max_tokens),
        }
        if self.provider_name == "nvidia":
            request_kwargs["top_p"] = 0.95
            request_kwargs["extra_body"] = {
                "chat_template_kwargs": {
                    "enable_thinking": bool(extended_thinking),
                }
            }
        resp = await client.chat.completions.create(**request_kwargs)
        msg_obj = resp.choices[0].message
        raw_text = msg_obj.content or ""
        reasoning_text = str(getattr(msg_obj, "reasoning_content", "") or "").strip()
        thinking, answer = extract_thinking_and_answer(raw_text)
        if reasoning_text and not thinking:
            thinking = reasoning_text
        usage: dict[str, int] = {}
        if getattr(resp, "usage", None):
            usage = {
                "input_tokens": int(getattr(resp.usage, "prompt_tokens", 0) or 0),
                "output_tokens": int(getattr(resp.usage, "completion_tokens", 0) or 0),
            }
        return LLMResponse(
            content=answer or raw_text,
            thinking=thinking,
            provider=self.provider_name,
            model=target_model,
            usage=usage,
        )

    def _limits(self, temperature: float | None, max_tokens: int | None) -> dict[str, Any]:
        """OpenAI's reasoning models take max_completion_tokens and reject a custom temperature."""
        limit = max_tokens or self.config.max_tokens
        if self.provider_name == "openai":
            # Reasoning counts towards the limit, so a small one could leave no room for the answer.
            return {"max_completion_tokens": max(limit, 16_000)}
        return {
            "max_tokens": limit,
            "temperature": self.config.temperature if temperature is None else temperature,
        }

    async def list_models(self) -> list[str]:
        return sorted([item.id async for item in self._get_client().models.list()])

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

        resp = await client.chat.completions.create(
            model=target_model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime_type or 'image/png'};base64,{b64_data}"},
                        },
                    ],
                }
            ],  # type: ignore[arg-type]
        )
        return (resp.choices[0].message.content or "").strip()

    async def generate_image(
        self,
        prompt: str,
        output_path: str | Path,
        model: str | None = None,
    ) -> ImageGenerationResult:
        client = self._get_client()
        target_model = model or self.config.image_gen_model or "gpt-image-1"
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)

        resp = await client.images.generate(
            model=target_model,
            prompt=prompt,
            size="1024x1024",
        )
        b64 = resp.data[0].b64_json
        if not b64:
            raise RuntimeError("OpenAI image generation did not return b64_json image bytes.")
        out.write_bytes(base64.b64decode(b64))
        return ImageGenerationResult(
            path=str(out),
            mime_type="image/png",
            provider=self.provider_name,
            model=target_model,
            prompt=prompt,
        )

    async def transcribe_audio(self, audio_path: str | Path, language: str | None = None) -> str:
        client = self._get_client()
        target_model = self.config.stt_model or "whisper-1"
        with Path(audio_path).open("rb") as audio_file:
            kwargs: dict[str, Any] = {"model": target_model, "file": audio_file}
            if language and language not in ("hinglish", "auto"):
                kwargs["language"] = language[:2]
            resp = await client.audio.transcriptions.create(**kwargs)
        return str(getattr(resp, "text", "")).strip()

    async def synthesize_speech(self, text: str, output_path: str | Path, voice: str = "alloy") -> Path:
        client = self._get_client()
        target_model = self.config.tts_model or "tts-1"
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        resp = await client.audio.speech.create(
            model=target_model,
            voice=voice,
            input=text,
        )
        out.write_bytes(resp.read())
        return out
