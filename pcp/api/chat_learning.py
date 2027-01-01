"""Private chat preference profiles. The profile key grants no workspace access."""

import asyncio
import hashlib
import os
import re
import secrets
from typing import Literal

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pcp.api.security import same_origin
from pcp.chat_learning import ChatLearner, blank, stats
from pcp.factual import page
from pcp.core.access import current_access
from pcp.tutor.storage import Collision, LocalStore, PrivateBlobStore

PATH = "/api/chat/learning"
OWNER_MESSAGE = 200_000
GUEST_MESSAGE = 20_000
CODE = re.compile(r"[A-Za-z0-9_-]{32}")


class ChatStore(PrivateBlobStore):
    @staticmethod
    def prefix(profile):
        return f"chat-learning/v1/{profile}/"


class Control(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["status", "feedback", "reset", "reset_base", "code", "join", "leave", "facts", "correct", "forget"]
    fact_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{24}$")
    value: str | None = Field(default=None, min_length=1, max_length=OWNER_MESSAGE)
    offset: int = Field(default=0, ge=0)
    label: Literal["short", "detailed", "simple", "example", "steps", "bullets", "formal", "friendly"] | None = None
    revision: int | None = Field(default=None, ge=0)
    code: str = Field(default="", max_length=32)


def cookie_name():
    return "pcp_chat_preferences_" + ("owner" if current_access().owner else "guest")


def cookie_options(policy):
    return dict(path="/api/chat", secure=policy.hosted, httponly=True, samesite="strict")


def learner(store, code):
    profile = hashlib.sha256(("pcp-chat-v1:" + code).encode()).hexdigest()
    return ChatLearner(store, profile)


def for_chat(request, req, policy):
    """Issue the device cookie on the first enabled chat, including streaming requests."""
    store = request.app.state.chat_store
    if req.base_only and (not req.learn_base or not req.learn_chat or not store or
                          not same_origin(request.headers) or req.attachments or req.project_id or
                          req.mode in {"code", "ctf"} or req.verify or req.message.lstrip().startswith("/")):
        raise HTTPException(422, "Pi Seed needs enabled chat learning and a regular text chat without verification.")
    if not req.learn_chat or not store or not same_origin(request.headers):
        return None, None
    name = cookie_name()
    code = request.cookies.get(name, "")
    cookie = None
    if not CODE.fullmatch(code):
        code = secrets.token_urlsafe(24)
        cookie = dict(key=name, value=code, max_age=365 * 86400, **cookie_options(policy))
    model = learner(store, code)
    model.learn_facts = req.learn_facts
    model.learn_base = req.learn_base
    model.base_only = req.base_only
    return model, cookie


def install_chat_learning(app, engine, policy):
    if policy.hosted:
        available = os.getenv("BLOB_STORE_ID") or os.getenv("BLOB_READ_WRITE_TOKEN")
        app.state.chat_store = ChatStore() if available else None
    else:
        app.state.chat_store = LocalStore(engine.config.resolve_path("data/chat_learning.sqlite3"))

    @app.post(PATH)
    async def control(request: Request):
        if not same_origin(request.headers) or request.headers.get("x-pcp-learning") != "chat":
            raise HTTPException(403, "Open Chat learning on this site.")
        client = policy.client_key(request.scope, request.headers)
        if not policy.limiter.allow("chat-settings:" + client, 40, 60):
            raise HTTPException(429, "Try again in a minute.")
        raw = bytearray()
        # Share the normal message budget; allow escaped Unicode and JSON framing.
        message_limit = OWNER_MESSAGE if current_access().owner else GUEST_MESSAGE
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 12 * message_limit + 1024:
                raise HTTPException(413, "Correction exceeds the chat request size.")
            raw.extend(chunk)
        try:
            req = Control.model_validate_json(raw)
        except ValidationError:
            raise HTTPException(422, "Invalid learning request.") from None
        if req.value and len(req.value) > message_limit:
            raise HTTPException(413, "Correction exceeds the chat message size.")
        name = cookie_name()
        if req.action == "leave":
            res = JSONResponse(stats(blank(), 0))
            res.delete_cookie(name, **cookie_options(policy))
            return res
        store = app.state.chat_store
        if not store:
            raise HTTPException(503, "Chat learning storage is unavailable.")
        code = request.cookies.get(name, "")
        if req.action == "join":
            if not policy.limiter.allow("chat-pair:" + client, 10, 600):
                raise HTTPException(429, "Too many attempts. Try again later.")
            code = req.code
        if not CODE.fullmatch(code):
            if req.action == "status":
                return stats(blank(), 0)
            raise HTTPException(400, "Use a valid chat pairing code or send your first message.")
        model = learner(store, code)
        try:
            async with asyncio.timeout(12):
                current = await model.load()
                if not model.revision and req.action != "status":
                    raise HTTPException(404, "No saved profile. Check your code or send a message first.")
                if req.action == "facts":
                    current["facts"] = page(model.model.get("knowledge", {}), req.offset)
                elif req.action in {"correct", "forget"}:
                    if req.revision is None or not req.fact_id or (req.action == "correct" and not req.value):
                        raise HTTPException(422, "Choose a fact from the current profile.")
                    current = await model.commit(req.action, expected=req.revision, fact_id=req.fact_id, value=req.value)
                elif req.action in {"feedback", "reset", "reset_base"}:
                    if req.revision is None or (req.action == "feedback" and not req.label):
                        raise HTTPException(422, "Choose a preference on the current profile.")
                    current = await model.commit(req.action, req.label, req.revision)
        except HTTPException:
            raise
        except Collision:
            raise HTTPException(409, "Another chat updated this profile. Refresh and try again.") from None
        except ValueError:
            if req.action in {"correct", "forget"}:
                raise HTTPException(422, "Check the fact. Use non-sensitive plain text.") from None
            raise HTTPException(422, "No chat to rate yet.") from None
        except Exception:
            raise HTTPException(503, "Learning is temporarily unavailable.") from None
        if req.action == "code":
            return JSONResponse({"code": code})
        response = JSONResponse(current)
        if req.action == "join":
            response.set_cookie(name, code, max_age=365 * 86400, **cookie_options(policy))
        return response
