"""Google Gemini Brain provider built on the official google-genai SDK."""

from __future__ import annotations

import asyncio
import inspect
import logging
import mimetypes
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TypeVar

from google import genai
from google.genai import types

from pcp.brain.base import (
    ImageGenerationResult,
    LLMProvider,
    LLMResponse,
    extract_thinking_and_answer,
    reasoning_effort,
)
from pcp.config.loader import ProviderConfig

logger = logging.getLogger(__name__)
_TRANSIENT_API_STATUS_CODES = {408, 429, 500, 502, 503, 504}
_AUTH_API_STATUS_CODES = {401, 403}
_MODEL_NOT_FOUND_STATUS_CODE = 404
_FLASH_FALLBACK_MODEL = "gemini-3.8-flash"
_LAST_RESORT_FLASH_MODEL = "gemini-3.6-flash"
_MODEL_NOT_FOUND_FALLBACK_MODEL = "gemini-3.1-flash-lite"
_FAST_FALLBACK_MODEL = "gemini-3.5-flash-lite"
_MAX_TEMPORARY_RETRIES = 1
# A busy model can take 20 s to say so. Only a quick refusal is worth asking again.
_QUICK_FAILURE_SECONDS = 5.0
# How long a model that was busy or too slow is tried last instead of first.
_BUSY_SECONDS = 300.0
_ResponseT = TypeVar("_ResponseT")


class GeminiProvider(LLMProvider):
    """Google Gemini LLM, Vision, Audio, and Imagen provider."""

    provider_name = "gemini"

    def __init__(self, config: ProviderConfig) -> None:
        self.config = config
        self._client: genai.Client | None = None
        self._vertex_client: genai.Client | None = None
        self._missing_models: set[str] = set()
        self._busy_until: dict[str, float] = {}

    def _candidates(self, target_model: str) -> list[str]:
        """Models to try in order: the chosen one, then fallbacks, with busy ones moved to the end."""
        available = self.config.available_models
        models = [target_model]
        if target_model.endswith("flash-lite"):
            # The larger models have a small free quota, which is kept for coding and CTF work.
            fallbacks = (_FAST_FALLBACK_MODEL, _MODEL_NOT_FOUND_FALLBACK_MODEL, _LAST_RESORT_FLASH_MODEL)
        else:
            fallbacks = (_LAST_RESORT_FLASH_MODEL, _FAST_FALLBACK_MODEL)
            if target_model != _FLASH_FALLBACK_MODEL:
                models.append(_FLASH_FALLBACK_MODEL)
        models += [m for m in fallbacks if m in available and m not in models]
        models = [m for m in models if m not in self._missing_models] or [_MODEL_NOT_FOUND_FALLBACK_MODEL]
        now = time.monotonic()
        return sorted(models, key=lambda m: self._busy_until.get(m, 0.0) > now)

    def _time_limit(self, model: str, models: list[str]) -> float:
        """The full timeout for the last model and the last one that is not busy, a short one for the rest."""
        limit = float(self.config.timeout_seconds)
        now = time.monotonic()
        free = [m for m in models if self._busy_until.get(m, 0.0) <= now]
        if model == models[-1] or (free and model == free[-1]):
            return limit
        return min(limit, float(self.config.fallback_after_seconds))

    def _generation_config(
        self,
        system_prompt: str,
        temperature: float | None,
        max_tokens: int | None,
        extended_thinking: bool = False,
    ) -> types.GenerateContentConfig:
        """Build the request settings.

        Gemini 3 and newer think before answering. Google asks callers to leave temperature at its
        default on these models, because a low value can make them loop, and to steer them with a
        thinking level instead. Older models keep the configured temperature.
        """
        options: dict = {
            "system_instruction": system_prompt or None,
            "max_output_tokens": max_tokens or self.config.max_output_tokens,
        }
        level = reasoning_effort(extended_thinking)
        if self._thinks():
            if level:
                # "minimal" is never sent: 3.8 Flash rejects it, and every model accepts low to high.
                options["thinking_config"] = types.ThinkingConfig(
                    thinking_level=level.upper(), include_thoughts=extended_thinking
                )
        else:
            options["temperature"] = self.config.temperature if temperature is None else temperature
        return types.GenerateContentConfig(**options)

    def _thinks(self) -> bool:
        """True when the configured models are Gemini 3 or newer, which take a thinking level."""
        name = self.config.default_model or ""
        return bool(re.match(r"gemini-([3-9]|\d{2,})", name))

    async def _pause_before_retry(self, model: str, attempt: int, started: float, exc: Exception) -> bool:
        """Wait and return True to ask the same model again, or mark it busy and return False."""
        quick = time.monotonic() - started < _QUICK_FAILURE_SECONDS
        # A used-up quota does not come back within a second.
        used_up = 429 in (getattr(exc, "status_code", None), getattr(exc, "code", None))
        if attempt < _MAX_TEMPORARY_RETRIES and quick and not used_up and not isinstance(exc, TimeoutError):
            await asyncio.sleep(0.5 * (2**attempt))
            return True
        self._busy_until[model] = time.monotonic() + _BUSY_SECONDS
        return False

    def is_configured(self) -> bool:
        return bool(self.config.enabled and self.config.resolve_api_key())

    def _get_client(self) -> genai.Client:
        api_key = self.config.resolve_api_key()
        if not api_key:
            raise RuntimeError(f"Missing API key in env var '{self.config.api_key_env}' for Gemini.")
        if self._client is None:
            self._client = genai.Client(api_key=api_key)
        return self._client

    def _get_vertex_client(self) -> genai.Client:
        api_key = self.config.resolve_api_key()
        if not api_key:
            raise RuntimeError(f"Missing API key in env var '{self.config.api_key_env}' for Gemini.")
        if self._vertex_client is None:
            self._vertex_client = genai.Client(vertexai=True, api_key=api_key)
        return self._vertex_client

    async def _call_with_client_fallback(
        self,
        operation: Callable[[genai.Client], Awaitable[_ResponseT]],
        *,
        can_retry: Callable[[], bool] | None = None,
    ) -> _ResponseT:
        api_key = self.config.resolve_api_key()
        try:
            client = self._get_client()
        except Exception:
            if not api_key or not api_key.startswith("AQ."):
                raise
            logger.warning("Standard Gemini client initialization failed; trying Vertex AI mode.")
            return await operation(self._get_vertex_client())

        try:
            return await operation(client)
        except Exception as exc:
            if (
                not api_key
                or not api_key.startswith("AQ.")
                or not _is_auth_api_error(exc)
                or (can_retry is not None and not can_retry())
            ):
                raise
            logger.warning("Standard Gemini API request was rejected; retrying in Vertex AI mode.")
            return await operation(self._get_vertex_client())

    async def _with_model_fallback(
        self,
        model: str,
        operation: Callable[[str], Awaitable[_ResponseT]],
        *,
        can_fallback: Callable[[], bool] | None = None,
    ) -> tuple[_ResponseT, str]:
        try:
            return await operation(model), model
        except Exception as exc:
            if not _is_model_not_found_error(exc) or (can_fallback is not None and not can_fallback()):
                raise
            self._missing_models.add(model)
            fallback_models = [
                fallback
                for fallback in (
                    _FLASH_FALLBACK_MODEL,
                    _LAST_RESORT_FLASH_MODEL,
                    _MODEL_NOT_FOUND_FALLBACK_MODEL,
                )
                if fallback != model and fallback not in self._missing_models
            ]
            last_error = exc
            for fallback_model in fallback_models:
                logger.warning(
                    "Gemini model %s was not found; retrying with %s.",
                    model,
                    fallback_model,
                )
                try:
                    return await operation(fallback_model), fallback_model
                except Exception as fallback_exc:
                    if not _is_model_not_found_error(fallback_exc) or (
                        can_fallback is not None and not can_fallback()
                    ):
                        raise
                    self._missing_models.add(fallback_model)
                    last_error = fallback_exc
            raise last_error

    async def generate(
        self,
        messages: list[dict[str, str]],
        system_prompt: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
        extended_thinking: bool = False,
    ) -> LLMResponse:
        target_model = model or self.config.default_model or _FLASH_FALLBACK_MODEL

        contents: list[types.Content] = []
        for msg in messages:
            role = "model" if msg.get("role") == "assistant" else "user"
            contents.append(
                types.Content(role=role, parts=[types.Part.from_text(text=msg.get("content", ""))])
            )

        response_model = target_model
        answered = False
        gen_cfg = self._generation_config(system_prompt, temperature, max_tokens, extended_thinking)
        models_to_try = self._candidates(target_model)
        for candidate_model in models_to_try:
            limit = self._time_limit(candidate_model, models_to_try)
            for attempt in range(_MAX_TEMPORARY_RETRIES + 1):
                started = time.monotonic()
                try:
                    async def generate_with_model(selected_model: str):
                        return await asyncio.wait_for(
                            self._call_with_client_fallback(
                                lambda active_client: active_client.aio.models.generate_content(
                                    model=selected_model,
                                    contents=contents,
                                    config=gen_cfg,
                                )
                            ),
                            limit,
                        )

                    resp, response_model = await self._with_model_fallback(
                        candidate_model,
                        generate_with_model,
                    )
                    answered = True
                    break
                except Exception as exc:
                    if not _is_temporary_api_error(exc):
                        raise
                    logger.exception(
                        "Temporary Gemini API error for model %s (attempt %d/%d)",
                        candidate_model,
                        attempt + 1,
                        _MAX_TEMPORARY_RETRIES + 1,
                    )
                    if await self._pause_before_retry(candidate_model, attempt, started, exc):
                        continue
                    if candidate_model == models_to_try[-1]:
                        raise
                    break
            if answered:
                break

        raw_text, summary = _text_and_thoughts(resp)
        thinking, answer = extract_thinking_and_answer(raw_text)
        thinking = thinking or summary
        usage: dict[str, int] = {}
        if getattr(resp, "usage_metadata", None):
            usage = {
                "input_tokens": int(getattr(resp.usage_metadata, "prompt_token_count", 0) or 0),
                "output_tokens": int(getattr(resp.usage_metadata, "candidates_token_count", 0) or 0),
            }
        return LLMResponse(
            content=answer or raw_text,
            thinking=thinking,
            provider=self.provider_name,
            model=response_model,
            usage=usage,
        )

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
        target_model = model or self.config.default_model or _FLASH_FALLBACK_MODEL
        contents = [
            types.Content(
                role="model" if msg.get("role") == "assistant" else "user",
                parts=[types.Part.from_text(text=msg.get("content", ""))],
            )
            for msg in messages
        ]

        gen_cfg = self._generation_config(system_prompt, temperature, max_tokens, extended_thinking)
        models_to_try = self._candidates(target_model)
        for candidate_model in models_to_try:
            limit = self._time_limit(candidate_model, models_to_try)
            for attempt in range(_MAX_TEMPORARY_RETRIES + 1):
                started = time.monotonic()
                emitted = False
                chunks: list[str] = []
                try:
                    async def stream_with_model(selected_model: str) -> None:
                        async def consume_stream(active_client: genai.Client) -> None:
                            nonlocal emitted
                            stream = active_client.aio.models.generate_content_stream(
                                model=selected_model,
                                contents=contents,
                                config=gen_cfg,
                            )
                            # The limit covers the wait for each piece, not the whole answer.
                            if inspect.isawaitable(stream):
                                stream = await asyncio.wait_for(stream, limit)
                            if not hasattr(stream, "__aiter__"):
                                raise TypeError("Gemini streaming API did not return an async iterator.")
                            pieces = stream.__aiter__()
                            while True:
                                try:
                                    chunk = await asyncio.wait_for(pieces.__anext__(), limit)
                                except StopAsyncIteration:
                                    break
                                text = chunk.text or ""
                                if text:
                                    emitted = True
                                    chunks.append(text)
                                    await on_token(text)

                        await self._call_with_client_fallback(
                            consume_stream,
                            can_retry=lambda: not emitted,
                        )

                    _, response_model = await self._with_model_fallback(
                        candidate_model,
                        stream_with_model,
                        can_fallback=lambda: not emitted,
                    )
                    raw_text = "".join(chunks)
                    thinking, answer = extract_thinking_and_answer(raw_text)
                    return LLMResponse(
                        content=answer or raw_text,
                        thinking=thinking,
                        provider=self.provider_name,
                        model=response_model,
                    )
                except Exception as exc:
                    if emitted:
                        raise
                    if not _is_temporary_api_error(exc):
                        raise
                    logger.exception(
                        "Temporary Gemini streaming error for model %s (attempt %d/%d)",
                        candidate_model,
                        attempt + 1,
                        _MAX_TEMPORARY_RETRIES + 1,
                    )
                    if await self._pause_before_retry(candidate_model, attempt, started, exc):
                        continue
                    if candidate_model == models_to_try[-1]:
                        raise
                    break

        raise RuntimeError("Gemini streaming ended without a response.")

    async def analyze_image(
        self,
        image_path: str | Path,
        prompt: str,
        model: str | None = None,
    ) -> str:
        path = Path(image_path)
        mime_type, _ = mimetypes.guess_type(str(path))
        data = path.read_bytes()
        target_model = model or self.config.vision_model or self.config.default_model or _FLASH_FALLBACK_MODEL

        async def analyze_with_model(selected_model: str):
            return await self._call_with_client_fallback(
                lambda active_client: active_client.aio.models.generate_content(
                    model=selected_model,
                    contents=[
                        types.Part.from_bytes(data=data, mime_type=mime_type or "image/png"),
                        prompt,
                    ],
                )
            )

        resp, _ = await self._with_model_fallback(target_model, analyze_with_model)
        return resp.text or ""

    async def generate_image(
        self,
        prompt: str,
        output_path: str | Path,
        model: str | None = None,
    ) -> ImageGenerationResult:
        target_model = model or self.config.image_gen_model or "gemini-nano-banana-2.1"
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)

        resp = await self._call_with_client_fallback(
            lambda active_client: active_client.aio.models.generate_content(
                model=target_model,
                contents=prompt,
                config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"]),
            )
        )
        blobs = [
            part.inline_data
            for candidate in (resp.candidates or [])
            if candidate.content
            for part in (candidate.content.parts or [])
            if part.inline_data and part.inline_data.data
        ]
        if not blobs:
            raise RuntimeError("Gemini image generation returned no images.")
        out.write_bytes(blobs[0].data)
        return ImageGenerationResult(
            path=str(out),
            mime_type=blobs[0].mime_type or "image/png",
            provider=self.provider_name,
            model=target_model,
            prompt=prompt,
        )

    async def list_models(self) -> list[str]:
        names = []
        async for item in await self._get_client().aio.models.list():
            if "generateContent" in (item.supported_actions or []):
                names.append((item.name or "").removeprefix("models/"))
        return sorted(filter(None, names))

    async def transcribe_audio(self, audio_path: str | Path, language: str | None = None) -> str:
        path = Path(audio_path)
        mime_type, _ = mimetypes.guess_type(str(path))
        lang_hint = f" in {language}" if language else ""
        audio_data = path.read_bytes()
        target_model = self.config.default_model or _FLASH_FALLBACK_MODEL

        async def transcribe_with_model(selected_model: str):
            return await self._call_with_client_fallback(
                lambda active_client: active_client.aio.models.generate_content(
                    model=selected_model,
                    contents=[
                        types.Part.from_bytes(data=audio_data, mime_type=mime_type or "audio/mpeg"),
                        f"Transcribe this audio accurately{lang_hint}. Return only the spoken transcript.",
                    ],
                )
            )

        resp, _ = await self._with_model_fallback(target_model, transcribe_with_model)
        return (resp.text or "").strip()


def _text_and_thoughts(resp) -> tuple[str, str]:
    """Split a reply into its answer text and the model's thought summary (shown only on request)."""
    answer: list[str] = []
    thoughts: list[str] = []
    candidates = getattr(resp, "candidates", None) or []
    content = getattr(candidates[0], "content", None) if candidates else None
    parts = getattr(content, "parts", None) if content is not None else None
    if not isinstance(parts, list):
        return getattr(resp, "text", "") or "", ""
    for part in parts:
        text = getattr(part, "text", None)
        if not isinstance(text, str) or not text:
            continue
        (thoughts if getattr(part, "thought", False) is True else answer).append(text)
    return "".join(answer), "\n\n".join(t.strip() for t in thoughts)


def _is_temporary_api_error(exc: Exception) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    status_code = getattr(exc, "status_code", None)
    if status_code is None:
        status_code = getattr(exc, "code", None)
    return status_code in _TRANSIENT_API_STATUS_CODES


def _is_auth_api_error(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None)
    if status_code is None:
        status_code = getattr(exc, "code", None)
    return status_code in _AUTH_API_STATUS_CODES


def _is_model_not_found_error(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None)
    if status_code is None:
        status_code = getattr(exc, "code", None)
    return str(status_code).upper() in {
        str(_MODEL_NOT_FOUND_STATUS_CODE),
        "NOT_FOUND",
    }
