"""Abstract LLM Provider contract and response parsing utilities."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class LLMToolCall(BaseModel):
    """Represents a structured tool invocation suggested by an LLM."""

    id: str = ""
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class LLMResponse(BaseModel):
    """Unified response returned across Gemini, Claude, OpenAI, and Local providers."""

    content: str
    thinking: str = ""
    tool_calls: list[LLMToolCall] = Field(default_factory=list)
    provider: str = ""
    model: str = ""
    usage: dict[str, int] = Field(default_factory=dict)


# The models that answered during the current request, newest last. Child tasks share the list.
_used_models: ContextVar[list[LLMResponse] | None] = ContextVar("pcp_used_models", default=None)


# How hard the model should think for the current request: "", "low", "medium" or "high".
# The orchestrator sets it from the chosen mode; providers that support a thinking depth read it.
_reasoning_effort: ContextVar[str] = ContextVar("pcp_reasoning_effort", default="")


def set_reasoning_effort(level: str):
    return _reasoning_effort.set(level if level in {"low", "medium", "high"} else "")


def reset_reasoning_effort(token) -> None:
    _reasoning_effort.reset(token)


def reasoning_effort(extended_thinking: bool = False) -> str:
    """The thinking depth to ask for. Extended Thinking always means the deepest level."""
    return "high" if extended_thinking else _reasoning_effort.get()


def track_models() -> list[LLMResponse]:
    used: list[LLMResponse] = []
    _used_models.set(used)
    return used


def note_model(response: LLMResponse) -> LLMResponse:
    used = _used_models.get()
    if used is not None:
        used.append(LLMResponse(content="", provider=response.provider, model=response.model))
    return response


class ImageGenerationResult(BaseModel):
    """Result returned by provider image generation."""

    path: str
    mime_type: str = "image/png"
    provider: str = ""
    model: str = ""
    prompt: str = ""


class BrainNotConfiguredError(RuntimeError):
    """Raised when an LLM call is attempted without any configured provider."""


def extract_thinking_and_answer(raw_text: str) -> tuple[str, str]:
    """Separate internal <thinking> CoT from user-facing <answer> cleanly."""
    if not raw_text:
        return "", ""

    thinking_parts = re.findall(r"<thinking>(.*?)</thinking>", raw_text, flags=re.S | re.I)
    thinking = "\n\n".join(part.strip() for part in thinking_parts if part.strip())

    answer_match = re.search(r"<answer>(.*?)</answer>", raw_text, flags=re.S | re.I)
    if answer_match:
        answer = answer_match.group(1).strip()
    else:
        answer = re.sub(r"<thinking>.*?</thinking>", "", raw_text, flags=re.S | re.I).strip()
        answer = re.sub(r"</?answer>", "", answer, flags=re.I).strip()

    return thinking, answer


def parse_json_object(raw_text: str) -> dict[str, Any]:
    """Extract a JSON object from raw model text, stripping markdown fences if present."""
    cleaned = raw_text.strip()
    # Decode from the first brace, so code fences inside string values cannot cut the object short.
    start = max(cleaned.find("{"), 0)
    data, _ = json.JSONDecoder(strict=False).raw_decode(cleaned[start:])
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object from model output")
    return data


class LLMProvider(ABC):
    """Abstract base class implemented by all PCP 6.1 Brain providers."""

    provider_name: str = "base"

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if credentials or local endpoint are configured."""

    @abstractmethod
    async def generate(
        self,
        messages: list[dict[str, str]],
        system_prompt: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
        extended_thinking: bool = False,
    ) -> LLMResponse:
        """Generate a text response for a list of chat messages."""

    async def generate_json(
        self,
        messages: list[dict[str, str]],
        system_prompt: str = "",
        schema_hint: str = "",
        model: str | None = None,
    ) -> dict[str, Any]:
        """Generate and parse a JSON object response."""
        json_system = system_prompt.strip()
        suffix = (
            "\n\nReturn ONLY a valid JSON object with no extra commentary."
            + (f"\nExpected schema:\n{schema_hint}" if schema_hint else "")
        )
        resp = await self.generate(
            messages=messages,
            system_prompt=(json_system + suffix).strip(),
            temperature=0.0,
            model=model,
        )
        note_model(resp)
        return parse_json_object(resp.content or resp.thinking)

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
        """Generate a completion and emit it as a single chunk when native streaming is unavailable."""
        response = await self.generate(
            messages=messages,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            model=model,
            extended_thinking=extended_thinking,
        )
        if response.content:
            await on_token(response.content)
        return response

    async def list_models(self) -> list[str]:
        """Ask the provider which models this key can use."""
        raise NotImplementedError(f"{self.provider_name} provider cannot list models")

    async def analyze_image(
        self,
        image_path: str | Path,
        prompt: str,
        model: str | None = None,
    ) -> str:
        """Analyze an image file with a vision-capable model."""
        raise NotImplementedError(f"{self.provider_name} provider does not support image analysis")

    async def generate_image(
        self,
        prompt: str,
        output_path: str | Path,
        model: str | None = None,
    ) -> ImageGenerationResult:
        """Generate an image from a text prompt and save it to output_path."""
        raise NotImplementedError(f"{self.provider_name} provider does not support image generation")

    async def transcribe_audio(
        self,
        audio_path: str | Path,
        language: str | None = None,
    ) -> str:
        """Transcribe an audio file to text if supported by this provider."""
        raise NotImplementedError(f"{self.provider_name} provider does not support audio transcription")
