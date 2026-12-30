"""PowerShell command execution with explicit approval for non-inspection commands."""

from __future__ import annotations

import asyncio
import contextvars
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

from pcp.workspace.service import WorkspaceService

_MAX_COMMAND_CHARS = 4000
_COMMAND_TIMEOUT_SECONDS = 180
_APPROVAL_TIMEOUT_SECONDS = 300
_MAX_OUTPUT_CHARS = 20_000
_READ_ONLY_PATTERNS = (
    re.compile(r"(?:Get-Location|pwd)\s*", re.IGNORECASE),
    re.compile(r"git\s+(?:status(?:\s+--short)?|diff(?:\s+--stat)?)\s*", re.IGNORECASE),
    re.compile(r"cat\s+([A-Za-z0-9_./-]+)\s*"),
    re.compile(r"python(?:3)?\s+--version\s*", re.IGNORECASE),
    re.compile(r"(?:Get-ChildItem|ls|dir)(?:\s+-Path\s+([A-Za-z0-9_./\\ -]+))?\s*", re.IGNORECASE),
    re.compile(r"Get-Content\s+-Path\s+([A-Za-z0-9_./\\ -]+)\s*", re.IGNORECASE),
)


def _shell_command(command: str) -> list[str]:
    """PowerShell where it exists, otherwise bash or sh."""
    powershell = "powershell.exe" if sys.platform == "win32" else shutil.which("pwsh")
    if powershell:
        return [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command]
    return [shutil.which("bash") or "/bin/sh", "-c", command]


def _keep_ends(output: str) -> str:
    """Long logs keep their start and their end, because errors and test summaries come last."""
    if len(output) <= _MAX_OUTPUT_CHARS:
        return output
    half = _MAX_OUTPUT_CHARS // 2
    return f"{output[:half]}\n[... {len(output) - _MAX_OUTPUT_CHARS} characters left out ...]\n{output[-half:]}"


class CommandExecutor:
    """Runs safe inspection commands immediately and gates all other commands."""

    def __init__(self, workspace: WorkspaceService) -> None:
        self.workspace = workspace
        self._approvals: dict[str, dict[str, Any]] = {}
        self._approval_futures: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._lock = asyncio.Lock()
        self._approval_event_callback: contextvars.ContextVar[
            Callable[[dict[str, Any]], Awaitable[None]] | None
        ] = contextvars.ContextVar("workspace_approval_event_callback", default=None)

    def set_approval_event_callback(
        self,
        callback: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> contextvars.Token[Callable[[dict[str, Any]], Awaitable[None]] | None]:
        return self._approval_event_callback.set(callback)

    def reset_approval_event_callback(
        self,
        token: contextvars.Token[Callable[[dict[str, Any]], Awaitable[None]] | None],
    ) -> None:
        self._approval_event_callback.reset(token)

    async def execute(self, command: str) -> dict[str, Any]:
        clean_command = command.strip()
        if not clean_command:
            raise ValueError("Command cannot be empty.")
        if len(clean_command) > _MAX_COMMAND_CHARS:
            raise ValueError(f"Commands are limited to {_MAX_COMMAND_CHARS} characters.")

        if self._is_read_only(clean_command):
            return await self._run(clean_command)

        approval_id = str(uuid4())
        callback = self._approval_event_callback.get()
        approval_future: asyncio.Future[dict[str, Any]] | None = None
        record = {
            "approval_id": approval_id,
            "command": clean_command,
            "status": "approval_required",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "_expires_at": asyncio.get_running_loop().time() + _APPROVAL_TIMEOUT_SECONDS,
            "output": "",
            "error": "",
            "return_code": None,
        }
        async with self._lock:
            self._expire_approvals()
            self._approvals[approval_id] = record
            if callback is not None:
                approval_future = asyncio.get_running_loop().create_future()
                self._approval_futures[approval_id] = approval_future
        public_record = self._public_record(record)
        public_record["message"] = "This command needs your approval before it can run."
        if callback is None:
            return public_record

        try:
            await callback({"event": "terminal_approval", "approval": public_record})
            return await asyncio.wait_for(
                asyncio.shield(approval_future),
                timeout=_APPROVAL_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            async with self._lock:
                record["status"] = "expired"
                record["error"] = "Approval request expired."
                self._approval_futures.pop(approval_id, None)
            return self._public_record(record)
        except BaseException:
            async with self._lock:
                self._approval_futures.pop(approval_id, None)
                self._approvals.pop(approval_id, None)
            raise

    async def decide(self, approval_id: str, approved: bool) -> dict[str, Any]:
        async with self._lock:
            record = self._approvals.get(approval_id)
            if record is None:
                raise ValueError("Approval request was not found or has expired.")
            if record["status"] != "approval_required":
                raise ValueError("This approval request has already been resolved.")
            if asyncio.get_running_loop().time() >= record["_expires_at"]:
                record["status"] = "expired"
                record["error"] = "Approval request expired."
                future = self._approval_futures.pop(approval_id, None)
                if future is not None and not future.done():
                    future.set_result(self._public_record(record))
                raise ValueError("Approval request was not found or has expired.")
            if not approved:
                record["status"] = "rejected"
                result = self._public_record(record)
                future = self._approval_futures.pop(approval_id, None)
                if future is not None and not future.done():
                    future.set_result(result)
                return result
            record["status"] = "running"
            command = record["command"]

        try:
            result = await self._run(command)
        except RuntimeError as exc:
            result = {
                "status": "failed",
                "output": "",
                "error": str(exc),
                "return_code": None,
            }
        async with self._lock:
            record.update(result)
            record["approval_id"] = approval_id
            public_record = self._public_record(record)
            future = self._approval_futures.pop(approval_id, None)
            if future is not None and not future.done():
                future.set_result(public_record)
        return public_record

    def _is_read_only(self, command: str) -> bool:
        for pattern in _READ_ONLY_PATTERNS:
            match = pattern.fullmatch(command)
            if match is None:
                continue
            path = match.group(1) if match.lastindex else None
            if path:
                try:
                    self.workspace.resolve(path.strip().strip("\"'"))
                except ValueError:
                    return False
            return True
        return False

    async def _run(self, command: str) -> dict[str, Any]:
        shell = _shell_command(command)

        env = {
            key: value
            for key, value in os.environ.items()
            if not re.search(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL|AUTH", key.upper())
        }
        try:
            process = await asyncio.create_subprocess_exec(
                *shell,
                cwd=str(self.workspace.root),
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except OSError as exc:
            raise RuntimeError(f"Could not start the terminal: {exc}") from exc

        try:
            output_bytes, _ = await asyncio.wait_for(
                process.communicate(),
                timeout=_COMMAND_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            process.kill()
            await process.communicate()
            return {
                "status": "failed",
                "output": "",
                "error": f"Command exceeded {_COMMAND_TIMEOUT_SECONDS} seconds and was terminated.",
                "return_code": process.returncode,
            }

        output = output_bytes.decode("utf-8", errors="replace")
        status = "completed" if process.returncode == 0 else "failed"
        return {
            "status": status,
            "output": _keep_ends(output),
            "error": "" if process.returncode == 0 else output[-2000:],
            "return_code": process.returncode,
        }

    def get_approval(self, approval_id: str) -> dict[str, Any] | None:
        record = self._approvals.get(approval_id)
        return self._public_record(record) if record is not None else None

    def _expire_approvals(self) -> None:
        now = asyncio.get_running_loop().time()
        for approval_id, record in list(self._approvals.items()):
            if record["status"] == "approval_required" and now >= record["_expires_at"]:
                record["status"] = "expired"
                record["error"] = "Approval request expired."
                future = self._approval_futures.pop(approval_id, None)
                if future is not None and not future.done():
                    future.set_result(self._public_record(record))
            elif record["status"] != "running" and now >= record["_expires_at"] + _APPROVAL_TIMEOUT_SECONDS:
                self._approvals.pop(approval_id, None)

    @staticmethod
    def _public_record(record: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in record.items() if not key.startswith("_") and key != "created_at"}
