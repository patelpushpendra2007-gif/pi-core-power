"""Personal, opt-in Web Tutor sync. Each pairing code controls just one private profile."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
from typing import Literal

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, model_validator

from pcp.api.security import same_origin
from pcp.core.access import current_access
from pcp.core.types import TutorHint
from pcp.tutor.model import load_tutor
from pcp.tutor.storage import MAX_BYTES, Collision, LocalStore, PrivateBlobStore

PATH = "/api/tutor/sync"
CODE = re.compile(r"[A-Za-z0-9_-]{32}")


class Example(TutorHint):
    model_config = ConfigDict(extra="forbid")
    ids: list[StrictInt] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def check(self):
        if self.ids != sorted(set(self.ids)) or self.ids[0] < 0 or self.ids[-1] > 0xffffffff:
            raise ValueError("Invalid word identifiers")
        if self.lesson is not None:
            if self.lesson.key != self.topic:
                raise ValueError("Topic and lesson must match")
        elif self.topic not in load_tutor()[0]["labels"]:
            raise ValueError("Unknown topic")
        return self


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: Literal["put", "remove", "clear"]
    row: Example | None = None


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["create", "join", "sync", "code", "leave"]
    code: str = Field(default="", max_length=32)
    profile: str = Field(default="", pattern=r"^(?:[a-f0-9]{24})?$")
    revision: int = Field(default=0, ge=0)
    changes: list[Change] = Field(default_factory=list)


def apply_changes(rows, changes):
    items = {tuple(row["ids"]): row for row in rows}
    for change in changes:
        if change.op == "clear":
            items.clear()
            continue
        if not change.row:
            raise HTTPException(422, "An example is required.")
        row = change.row.model_dump(exclude_none=True)
        ids = tuple(row["ids"])
        old = items.get(ids)
        if change.op == "remove":
            if old == row:
                del items[ids]
        elif old != row and (not old or row["confirmed"] or not old["confirmed"]):
            items.pop(ids, None)
            items[ids] = row
    return list(items.values())


async def update(store, profile, req):
    for _ in range(4):
        try:
            rev, rows = await store.read(profile)
            if req.action == "create" and rev:
                raise HTTPException(409, "Please create a new profile.")
            if not rev and req.action != "create":
                raise HTTPException(404, "Check your sync code.")
            if rev and req.revision > rev:
                raise HTTPException(409, "Refresh and retry sync.")
            if rev and any(c.op == "clear" for c in req.changes) and req.revision != rev:
                raise HTTPException(409, "Another device has changes. Refresh before clearing.")
            updated = apply_changes(rows, req.changes)
            if updated != rows or not rev:
                body = json.dumps(updated, separators=(",", ":")).encode()
                if len(body) > MAX_BYTES:
                    raise HTTPException(413, "This profile is out of sync storage.")
                await store.write(profile, rev, body)
                rev += 1
            return {"profile": profile[:24], "revision": rev, "rows": updated}
        except Collision:
            await asyncio.sleep(0.08)
    raise HTTPException(409, "Another device is saving. Try again.")


def install_sync(app, engine, policy):
    if policy.hosted:
        store = PrivateBlobStore() if os.getenv("BLOB_STORE_ID") or os.getenv("BLOB_READ_WRITE_TOKEN") else None
    else:
        store = LocalStore(engine.config.resolve_path("data/tutor_sync.sqlite3"))
    app.state.tutor_store = store

    @app.post(PATH)
    async def sync(request: Request):
        if not same_origin(request.headers) or request.headers.get("x-pcp-tutor") != "sync":
            raise HTTPException(403, "Open Web Practice on this site.")
        practice = engine.skills.get("web-basics")
        if not practice or practice.source != "built-in" or (not current_access().owner and not policy.guest_chat):
            raise HTTPException(403, "Practice unavailable.")
        client = policy.client_key(request.scope, request.headers)
        if not policy.limiter.allow("sync:" + client, 40, 60):
            raise HTTPException(429, "Please wait a minute before syncing.")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_BYTES * 2:
                raise HTTPException(413, "This update is too large.")
            raw.extend(chunk)
        try:
            req = SyncRequest.model_validate_json(raw)
        except ValidationError:
            raise HTTPException(422, "Invalid sync data.") from None

        role = "owner" if current_access().owner else "guest"
        name = "pcp_tutor_" + role
        cookie = dict(path=PATH, secure=policy.hosted, httponly=True, samesite="strict")
        if req.action == "leave":
            response = JSONResponse({"left": True})
            response.delete_cookie(name, **cookie)
            return response
        store = app.state.tutor_store
        if store is None:
            raise HTTPException(503, "Private learning storage is not connected.")
        code = request.cookies.get(name, "")
        if req.action in {"create", "join"}:
            if not policy.limiter.allow("pair:" + client, 10, 600):
                raise HTTPException(429, "Too many pairing attempts. Try again later.")
            if any(c.op != "put" for c in req.changes):
                raise HTTPException(422, "Only examples can be imported.")
            code = secrets.token_urlsafe(24) if req.action == "create" else req.code
        if not CODE.fullmatch(code):
            raise HTTPException(401, "Reconnect this device with your sync code.")
        profile = hashlib.sha256(("web-tutor-v2:" + code).encode()).hexdigest()
        if req.action in {"sync", "code"} and not secrets.compare_digest(profile[:24], req.profile):
            raise HTTPException(401, "Reconnect this device with your sync code.")
        if req.action == "code":
            return JSONResponse({"code": code})
        try:
            async with asyncio.timeout(24):
                result = await update(store, profile, req)
        except HTTPException:
            raise
        except Exception as exc:
            # Avoid disclosing Blob credentials, private paths or pairing codes.
            print("Tutor sync failed", type(exc).__name__)
            raise HTTPException(503, "Sync is temporarily unavailable. Retry shortly.") from None
        response = JSONResponse(result)
        if req.action in {"create", "join"}:
            response.set_cookie(name, code, max_age=365 * 86400, **cookie)
        return response
