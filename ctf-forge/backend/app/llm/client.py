"""Streaming client for OpenAI-compatible chat APIs (Ollama, vLLM, hosted)."""
from __future__ import annotations

import json
import re
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .config import Profile

ChatMessage = dict[str, Any]


class LLMError(Exception):
    """A model problem, worded for the user."""


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any]
    id: str = field(default_factory=lambda: "call_" + uuid.uuid4().hex[:12])
    error: str | None = None  # set when the arguments were not valid JSON


@dataclass
class Completion:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


class LLM(Protocol):
    profile: Profile

    def stream(self, messages: Sequence[ChatMessage], tools: list[dict[str, Any]] | None = None,
               ) -> AsyncIterator[str | Completion]:
        """Yield text pieces, then one final Completion."""
        ...


class OpenAICompatLLM:
    def __init__(self, profile: Profile, http: httpx.AsyncClient) -> None:
        self.profile, self.http = profile, http

    async def stream(self, messages: Sequence[ChatMessage], tools: list[dict[str, Any]] | None = None,
                     ) -> AsyncIterator[str | Completion]:
        p = self.profile
        if not p.available:
            raise LLMError(f"The “{p.label}” model needs the {p.api_key_env} environment variable.")
        body: dict[str, Any] = {"model": p.model, "messages": list(messages), "stream": True,
                                "temperature": p.temperature, "max_tokens": p.max_output_tokens}
        if tools:
            body["tools"] = tools
        headers = {"Authorization": f"Bearer {p.api_key}"} if p.api_key else {}
        text, calls = "", {}  # type: str, dict[int, dict[str, str]]
        try:
            async with self.http.stream("POST", f"{p.base_url.rstrip('/')}/chat/completions", json=body,
                                        headers=headers, timeout=httpx.Timeout(600, connect=10)) as response:
                if response.status_code >= 400:
                    raise self._http_error(response.status_code, (await response.aread()).decode("utf-8", "replace"))
                async for line in response.aiter_lines():
                    if not line.startswith("data:") or (data := line[5:].strip()) == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if chunk.get("error"):
                        raise LLMError(f"The model server reported: {str(chunk['error'])[:300]}")
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if piece := delta.get("content"):
                            text += piece
                            yield piece
                        for part in delta.get("tool_calls") or []:
                            call = calls.setdefault(part.get("index") or 0, {"id": "", "name": "", "arguments": ""})
                            call["id"] = part.get("id") or call["id"]
                            fn = part.get("function") or {}
                            call["name"] += fn.get("name") or ""
                            call["arguments"] += fn.get("arguments") or ""
        except httpx.ConnectError as exc:
            raise LLMError(f"No model server answers at {p.base_url}. Is Ollama running?") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"The model connection failed ({type(exc).__name__}).") from exc
        parsed = [self._parse(c) for _, c in sorted(calls.items())]
        if not parsed and tools:
            parsed = tool_calls_from_text(text, {t["function"]["name"] for t in tools})
        yield Completion(text=text, tool_calls=parsed)

    def _http_error(self, status: int, body: str) -> LLMError:
        p = self.profile
        if status == 404:
            return LLMError(f"The model “{p.model}” is not installed. Run: ollama pull {p.model}")
        if status in (401, 403):
            return LLMError(f"The model provider rejected the API key in {p.api_key_env}.")
        if status == 429:
            return LLMError("The model provider's rate limit is reached. Try again later.")
        return LLMError(f"The model server answered {status}: {body[:300]}")

    @staticmethod
    def _parse(raw: dict[str, str]) -> ToolCall:
        call = ToolCall(name=raw["name"], arguments={})
        if raw["id"]:
            call.id = raw["id"]
        try:
            args = json.loads(raw["arguments"] or "{}")
            if not isinstance(args, dict):
                raise ValueError("not an object")
            call.arguments = without_nul(args)
        except ValueError as exc:
            call.error = f"The arguments were not valid JSON: {exc}"
        return call


def without_nul(value: Any) -> Any:
    """PostgreSQL and argv cannot hold NUL characters."""
    if isinstance(value, str):
        return value.replace("\0", "")
    if isinstance(value, dict):
        return {k: without_nul(v) for k, v in value.items()}
    return [without_nul(v) for v in value] if isinstance(value, list) else value


def tool_calls_from_text(text: str, names: set[str]) -> list[ToolCall]:
    """Small local models often write a tool call as text; accept that form too.

    Understands <tool_call>{...}</tool_call>, fenced ```json blocks, and a bare
    JSON object, as long as it names a real tool.
    """
    calls: list[ToolCall] = []
    decoder = json.JSONDecoder(strict=False)  # strict=False: allow raw newlines in strings
    position = 0
    while (match := re.compile(r'\{\s*"').search(text, position)) is not None:
        try:
            value, end = decoder.raw_decode(text, match.start())
        except ValueError:
            position = match.start() + 1
            continue
        position = end
        if isinstance(value, dict) and value.get("name") in names:
            args = value.get("arguments", value.get("parameters", {}))
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = None
            if isinstance(args, dict):
                calls.append(ToolCall(name=value["name"], arguments=without_nul(args)))
    return calls


def strip_tool_text(text: str) -> str:
    """The prose around a textual tool call, for showing to the user."""
    text = re.sub(r"<tool_call>.*?(</tool_call>|$)", "", text, flags=re.S)
    return re.sub(r'```(?:json)?\s*\{\s*"name".*?(```|$)', "", text, flags=re.S).strip()


def estimate_tokens(messages: Sequence[ChatMessage]) -> int:
    return sum(len(json.dumps(m, ensure_ascii=False)) for m in messages) // 3
