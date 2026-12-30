"""What the agent needs from a sandbox. Docker is the only shipped implementation."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

OnOutput = Callable[[bytes], Awaitable[None]]


class SandboxError(Exception):
    """A sandbox problem that is safe to show to the user."""


@dataclass
class ExecResult:
    output: bytes = b""
    exit_code: int | None = None
    duration_ms: int = 0
    timed_out: bool = False
    truncated: bool = False

    @property
    def text(self) -> str:
        return self.output.decode("utf-8", "replace").replace("\0", "\N{REPLACEMENT CHARACTER}")


@dataclass(frozen=True)
class EgressTarget:
    host: str  # as the user typed it
    port: int
    ip: str  # resolved and validated by the backend
    alias: str  # name inside the sandbox


@dataclass
class Entry:
    name: str
    path: str
    kind: str  # file dir link
    size: int = 0


@dataclass
class SandboxInfo:
    running: bool
    targets: list[EgressTarget] = field(default_factory=list)


class Sandbox(Protocol):
    """One session's sandbox."""

    async def exec(self, command: str, timeout: int, on_output: OnOutput | None = None) -> ExecResult: ...
    async def read_file(self, path: str, offset: int, length: int) -> ExecResult: ...
    async def write_file(self, path: str, data: bytes) -> ExecResult: ...
    async def list_dir(self, path: str) -> ExecResult: ...
