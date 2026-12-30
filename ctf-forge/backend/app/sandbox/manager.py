"""Sessions <-> sandboxes: lazy start, audit log, idle reaping, disk quota."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import Settings
from .base import EgressTarget, ExecResult, OnOutput, SandboxError
from .docker_driver import DockerDriver, Shell, quote

log = logging.getLogger("forge.sandbox")


@dataclass
class SessionSpec:
    """What a sandbox must contain, read from the database when it starts."""

    user_id: str
    files: list[tuple[Path, str]] = field(default_factory=list)  # (stored path, name)
    targets: list[EgressTarget] = field(default_factory=list)


@dataclass
class AuditRecord:
    session_id: str
    user_id: str
    source: str
    command: str
    result: ExecResult


class SandboxManager:
    def __init__(self, settings: Settings, driver: DockerDriver,
                 load_spec: Callable[[str], Awaitable[SessionSpec | None]],
                 audit: Callable[[AuditRecord], Awaitable[None]],
                 notify: Callable[[str, dict[str, Any]], Awaitable[None]]) -> None:
        self.settings, self.driver = settings, driver
        self._load_spec, self._audit, self._notify = load_spec, audit, notify
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._last_used: dict[str, float] = {}
        self._busy: Counter[str] = Counter()
        self._users: dict[str, str] = {}
        self._over_quota: set[str] = set()

    # --- lifecycle -----------------------------------------------------------
    def touch(self, sid: str) -> None:
        self._last_used[sid] = time.monotonic()

    async def ensure(self, sid: str) -> None:
        """Start the sandbox if it is not running, with its files and targets."""
        async with self._locks[sid]:
            self.touch(sid)
            if sid in self._users and await self.driver.is_running(sid):
                return
            spec = await self._load_spec(sid)
            if spec is None:
                raise SandboxError("This session no longer exists.")
            if not await self.driver.is_running(sid):
                if len(self._last_used) > self.settings.max_sandboxes:
                    self._last_used.pop(sid, None)
                    raise SandboxError("Too many sandboxes are running. Reset or close another session first.")
                await self._notify(sid, {"type": "sandbox", "state": "starting"})
                fresh = await self.driver.start(sid)
                if fresh:
                    for source, name in spec.files:
                        await self.driver.put_file(sid, source, name)
                if spec.targets:
                    await self.driver.set_targets(sid, spec.targets)
            self._users[sid] = spec.user_id
            await self._notify(sid, {"type": "sandbox", "state": "running"})

    async def destroy(self, sid: str, purge: bool) -> None:
        async with self._locks[sid]:
            await self.driver.destroy(sid, purge)
            self._last_used.pop(sid, None)
            self._users.pop(sid, None)
            self._over_quota.discard(sid)
        await self._notify(sid, {"type": "sandbox", "state": "stopped"})

    async def apply_targets(self, sid: str, targets: list[EgressTarget]) -> None:
        """Apply an allowlist change now if the sandbox runs; else it applies at start."""
        async with self._locks[sid]:
            if await self.driver.is_running(sid):
                await self.driver.set_targets(sid, targets)

    async def add_file(self, sid: str, source: Path, name: str) -> None:
        await self.ensure(sid)
        await self.driver.put_file(sid, source, name)

    # --- running things ------------------------------------------------------
    async def run(self, sid: str, command: str, timeout: int, source: str,
                  on_output: OnOutput | None = None, cap: int | None = None) -> ExecResult:
        """Run a command and write it to the audit log, whatever happens to it."""
        await self.ensure(sid)
        if sid in self._over_quota:
            await self._check_quota(sid)
            if sid in self._over_quota and not command.lstrip().startswith(("rm ", "ls", "du ")):
                raise SandboxError(f"/challenge is over its {self.settings.sandbox_disk_mb} MB quota. "
                                   "Delete files with rm first.")
        timeout = max(1, min(timeout, self.settings.max_command_timeout))
        self._busy[sid] += 1
        result = ExecResult()
        try:
            result = await self.driver.exec(sid, command, timeout, cap or self.settings.output_cap_bytes, on_output)
            return result
        finally:
            self._busy[sid] -= 1
            self.touch(sid)
            await asyncio.shield(self.audit(sid, source, command, result))

    async def audit(self, sid: str, source: str, command: str, result: ExecResult) -> None:
        await self._audit(AuditRecord(sid, self._users.get(sid, ""), source, command, result))

    async def write_file(self, sid: str, path: str, data: bytes) -> ExecResult:
        await self.ensure(sid)
        result = await self.driver.exec(sid, "", 30, 4096, stdin=data,
                                        argv=["/opt/forge/bin/forge-write", path, str(len(data))])
        await self.audit(sid, "agent", f"[write_file] {path} ({len(data)} bytes)", result)
        return result

    async def read_file(self, sid: str, path: str, offset: int, length: int) -> ExecResult:
        return await self.run(sid, f"tail -c +{offset + 1} -- {quote(path)} | head -c {length}", 20, "agent")

    async def list_dir(self, sid: str, path: str) -> ExecResult:
        return await self.run(sid, f"ls -la --group-directories-first -- {quote(path)}", 20, "agent")

    async def triage(self, sid: str, name: str) -> dict[str, Any]:
        command = (f"/opt/forge/triage.py {quote('/challenge/' + name)} "
                   f"--max-extract-mb {self.settings.max_extract_mb}")
        result = await self.run(sid, command, 300, "system", cap=8 * 1024 * 1024)
        if result.timed_out:
            raise SandboxError("Triage took longer than 5 minutes.")
        try:
            return json.loads(result.output)
        except ValueError as exc:
            raise SandboxError(f"Triage failed: {result.text[-300:]}") from exc

    async def shell(self, sid: str, cols: int, rows: int) -> Shell:
        await self.ensure(sid)
        return await self.driver.shell(sid, cols, rows)

    def hold(self, sid: str, delta: int) -> None:
        """An open terminal or a running agent keeps the sandbox from being reaped."""
        self._busy[sid] += delta
        self.touch(sid)

    # --- background upkeep ---------------------------------------------------
    async def reconcile(self, known: set[str]) -> None:
        """After a restart: drop sandboxes of deleted sessions, adopt the others."""
        for sid in await self.driver.list_sessions():
            if sid not in known:
                await self.driver.destroy(sid, purge=True)
            elif await self.driver.is_running(sid):
                self.touch(sid)

    async def shutdown(self) -> None:
        """Leave no container behind when the app stops. Files stay in the volumes."""
        await asyncio.gather(*(self.destroy(sid, purge=False) for sid in list(self._last_used)), return_exceptions=True)

    async def upkeep(self) -> None:
        limit = self.settings.sandbox_idle_minutes * 60
        for sid, used in list(self._last_used.items()):
            try:
                if self._busy[sid] <= 0 and time.monotonic() - used > limit:
                    log.info("sandbox %s idle, removing it", sid)
                    await self.destroy(sid, purge=False)  # files stay in the volume
                elif await self.driver.is_running(sid):
                    await self._check_quota(sid)
            except Exception:
                log.exception("upkeep of %s failed", sid)

    async def _check_quota(self, sid: str) -> None:
        if await self.driver.usage_mb(sid) > self.settings.sandbox_disk_mb:
            self._over_quota.add(sid)
        else:
            self._over_quota.discard(sid)

    async def upkeep_forever(self) -> None:
        while True:
            await asyncio.sleep(self.settings.reaper_seconds)
            await self.upkeep()


class SessionSandbox:
    """The `Sandbox` protocol for one session, as the agent sees it."""

    def __init__(self, manager: SandboxManager, sid: str) -> None:
        self._m, self._sid = manager, sid

    async def exec(self, command: str, timeout: int, on_output: OnOutput | None = None) -> ExecResult:
        return await self._m.run(self._sid, command, timeout, "agent", on_output)

    async def read_file(self, path: str, offset: int, length: int) -> ExecResult:
        return await self._m.read_file(self._sid, path, offset, length)

    async def write_file(self, path: str, data: bytes) -> ExecResult:
        return await self._m.write_file(self._sid, path, data)

    async def list_dir(self, path: str) -> ExecResult:
        return await self._m.list_dir(self._sid, path)
