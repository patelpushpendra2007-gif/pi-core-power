"""The six agent tools: their schemas and what they do."""
from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from ..llm.client import ToolCall
from ..sandbox.base import OnOutput, Sandbox

WHY = {
    "observation": {"type": "string", "description": "What the previous result showed"},
    "hypothesis": {"type": "string", "description": "What you expect from this step, and why"},
    "approach": {"type": "string", "description": "2-5 word name of the current strategy"},
}


def _tool(name: str, description: str, params: dict[str, Any], required: list[str], why: bool = True) -> dict[str, Any]:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": {**(WHY if why else {}), **params}, "required": required}}}


TOOLS = [
    _tool("run_command", "Run a bash command in the sandbox and get its output.",
          {"command": {"type": "string"},
           "timeout": {"type": "integer", "description": "Seconds, default 60, at most 600"}}, ["command"]),
    _tool("read_file", "Read part of a file as text (binary files come back as a hex dump).",
          {"path": {"type": "string"}, "offset": {"type": "integer"}, "length": {"type": "integer"}}, ["path"]),
    _tool("write_file", "Create or replace a file, for example a solver script.",
          {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    _tool("list_dir", "List a directory.", {"path": {"type": "string"}}, ["path"]),
    _tool("search_knowledge_base", "Search CTF notes and tool guides for a technique.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("submit_flag", "Submit the final flag. It must have appeared in tool output.",
          {"flag": {"type": "string"}, "vulnerability": {"type": "string", "description": "The weakness, in one line"}},
          ["flag"], why=False),
]
NAMES = {t["function"]["name"] for t in TOOLS}
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-Z\\-_])")


class KnowledgeBase(Protocol):
    async def search(self, query: str, k: int = 4, category: str | None = None) -> list[Any]: ...
    def format(self, hits: list[Any]) -> str: ...


@dataclass
class ToolResult:
    text: str
    ok: bool
    evidence: bool = False  # may this output prove a flag?
    exit_code: int | None = None
    duration_ms: int | None = None


def clip(text: str, head: int = 5000, tail: int = 2500) -> str:
    """Keep the start and the end: errors are usually at the end."""
    if len(text) <= head + tail:
        return text
    return f"{text[:head]}\n[... {len(text) - head - tail} characters cut; use grep, head or tail ...]\n{text[-tail:]}"


def printable(data: bytes) -> bool:
    return b"\0" not in data and sum(c < 9 or 13 < c < 32 for c in data) <= len(data) * 0.05


def hexdump(data: bytes, base: int = 0) -> str:
    rows = []
    for i in range(0, len(data), 16):
        row = data[i:i + 16]
        ascii_part = "".join(chr(c) if 32 <= c < 127 else "." for c in row)
        rows.append(f"{base + i:08x}  {row.hex(' '):<47}  {ascii_part}")
    return "\n".join(rows)


def text_arg(args: dict[str, Any], name: str) -> str:
    value = args.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"`{name}` is required and must be a non-empty string.")
    return value


def int_arg(args: dict[str, Any], name: str, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(args.get(name) or default)))
    except (TypeError, ValueError):
        return default


class Toolbox:
    def __init__(self, sandbox: Sandbox, kb: KnowledgeBase | None, category: str, default_timeout: int = 60) -> None:
        self.sandbox, self.kb, self.category, self.default_timeout = sandbox, kb, category, default_timeout
        self._handlers: dict[str, Callable[[dict[str, Any], OnOutput | None], Awaitable[ToolResult]]] = {
            "run_command": self._run, "read_file": self._read, "write_file": self._write,
            "list_dir": self._list, "search_knowledge_base": self._search}

    async def call(self, call: ToolCall, on_output: OnOutput | None = None) -> ToolResult:
        if call.error:
            return ToolResult(call.error, ok=False)
        if call.name not in self._handlers:
            return ToolResult(f"Unknown tool {call.name!r}. Available: {', '.join(sorted(NAMES))}", ok=False)
        try:
            return await self._handlers[call.name](call.arguments, on_output)
        except ValueError as exc:
            return ToolResult(f"Bad arguments: {exc}", ok=False)

    async def _run(self, args: dict[str, Any], on_output: OnOutput | None) -> ToolResult:
        timeout = int_arg(args, "timeout", self.default_timeout, 1, 600)
        r = await self.sandbox.exec(text_arg(args, "command"), timeout, on_output)
        notes = [f"exit code {r.exit_code}"]
        if r.timed_out:
            notes = [f"TIMED OUT after {timeout}s; make it faster or raise `timeout`"]
        if r.truncated:
            notes.append("output cap reached, command killed")
        body = ANSI.sub("", r.text).strip()
        return ToolResult(f"[{'; '.join(notes)}]\n{body or '(no output)'}", evidence=True, exit_code=r.exit_code,
                          ok=r.exit_code == 0 and not r.timed_out, duration_ms=r.duration_ms)

    async def _read(self, args: dict[str, Any], _: OnOutput | None) -> ToolResult:
        offset = int_arg(args, "offset", 0, 0, 1 << 40)
        r = await self.sandbox.read_file(text_arg(args, "path"), offset, int_arg(args, "length", 6000, 1, 20000))
        body = r.text if printable(r.output) else hexdump(r.output[:2048], offset)
        missing = r.exit_code != 0 or "tail: cannot open" in body[:200]
        return ToolResult(body or "(empty)", ok=not missing, evidence=True, exit_code=r.exit_code,
                          duration_ms=r.duration_ms)

    async def _write(self, args: dict[str, Any], _: OnOutput | None) -> ToolResult:
        path, content = text_arg(args, "path"), str(args.get("content", ""))
        r = await self.sandbox.write_file(path, content.encode())
        ok = r.exit_code == 0
        return ToolResult(f"Wrote {len(content.encode())} bytes to {path}" if ok else r.text or "write failed", ok=ok,
                          exit_code=r.exit_code, duration_ms=r.duration_ms)

    async def _list(self, args: dict[str, Any], _: OnOutput | None) -> ToolResult:
        r = await self.sandbox.list_dir(str(args.get("path") or "/challenge"))
        return ToolResult(r.text.strip(), ok=r.exit_code == 0, evidence=True, exit_code=r.exit_code,
                          duration_ms=r.duration_ms)

    async def _search(self, args: dict[str, Any], _: OnOutput | None) -> ToolResult:
        query = text_arg(args, "query")
        hits = await self.kb.search(query, category=self.category) if self.kb else []
        # Not evidence: notes may quote flags of other challenges.
        return ToolResult(self.kb.format(hits) if self.kb and hits else "No matching notes.", ok=bool(hits))
