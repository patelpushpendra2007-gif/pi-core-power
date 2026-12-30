"""WebSockets: the session's event stream, and the interactive terminal."""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import re

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..db import db
from ..models import Session
from ..sandbox.base import ExecResult, SandboxError
from ..security import origin_ok, user_from_connection
from ..services import services

router = APIRouter()
AUDIT = re.compile(rb"\x1b\]777;forge;(\d+);([A-Za-z0-9+/=]*)\x07")
AUDIT_START = b"\x1b]777;forge;"
MAX_INPUT = 64 * 1024


async def _authorise(ws: WebSocket, session_id: str) -> bool:
    """Same checks as the REST API. The browser sends the cookie, so check Origin too."""
    if origin_ok(ws):
        async with db.session() as s:
            user = await user_from_connection(ws, s)
            session = await s.get(Session, session_id)
            if user and session and session.user_id == user.id:
                await ws.accept()
                return True
    await ws.close(4401)
    return False


@router.websocket("/ws/sessions/{session_id}")
async def events(ws: WebSocket, session_id: str) -> None:
    if not await _authorise(ws, session_id):
        return
    with services.hub.subscribe(session_id) as queue:
        await ws.send_json({"type": "ready"})

        async def send() -> None:
            while (event := await queue.get()) is not None:
                await ws.send_json(event)
            await ws.close(4408)  # fell behind; the client reconnects and reloads

        sender = asyncio.create_task(send())
        try:
            while True:  # clients only send pings; this notices the disconnect
                await ws.receive_text()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            sender.cancel()


class AuditFilter:
    """Takes the shell's audit escape sequences out of the terminal stream."""

    def __init__(self) -> None:
        self._held = b""

    def feed(self, data: bytes) -> tuple[bytes, list[tuple[int, str]]]:
        data, self._held = self._held + data, b""
        commands = []
        for code, encoded in AUDIT.findall(data):
            try:
                commands.append((int(code), base64.b64decode(encoded).decode("utf-8", "replace")))
            except (binascii.Error, ValueError):
                continue
        data = AUDIT.sub(b"", data)
        # A sequence may be cut at the end of a read: hold that tail back.
        start = data.rfind(b"\x1b")
        if start >= 0:
            tail = data[start:]
            if len(tail) < 30_000 and (AUDIT_START.startswith(tail) or tail.startswith(AUDIT_START)):
                data, self._held = data[:start], tail
        return data, commands


@router.websocket("/ws/sessions/{session_id}/terminal")
async def terminal(ws: WebSocket, session_id: str, cols: int = 80, rows: int = 24) -> None:
    if not await _authorise(ws, session_id):
        return
    try:
        shell = await services.sandboxes.shell(session_id, cols, rows)
    except (SandboxError, OSError) as exc:
        await ws.send_bytes(f"\r\n\x1b[31m{exc}\x1b[0m\r\n".encode())
        await ws.close(1011)
        return
    services.sandboxes.hold(session_id, 1)
    audit = AuditFilter()

    async def pump() -> None:
        while (data := await shell.read()) is not None:
            data, commands = audit.feed(data)
            for code, command in commands:
                await services.sandboxes.audit(session_id, "user", command, ExecResult(exit_code=code))
            if data:
                await ws.send_bytes(data)
        await ws.close(1000)

    reader = asyncio.create_task(pump())
    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if data := message.get("bytes"):
                await shell.write(data[:MAX_INPUT])
            elif text := message.get("text"):
                size = json.loads(text)
                await shell.resize(int(size["cols"]), int(size["rows"]))
            services.sandboxes.touch(session_id)
    except (WebSocketDisconnect, RuntimeError, ValueError, KeyError, TypeError, OSError):
        pass
    finally:
        reader.cancel()
        services.sandboxes.hold(session_id, -1)
        await shell.close()
