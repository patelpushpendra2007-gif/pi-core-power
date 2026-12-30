"""Passwords, JWT sessions, and who may see what."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection

from .config import get_settings
from .db import get_db
from .models import Session, User

COOKIE = "forge_session"
_hasher = PasswordHasher()
# Verified when the account does not exist, so both cases take the same time.
_DUMMY = _hasher.hash("no such account")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, stored: str | None) -> bool:
    try:
        return _hasher.verify(stored or _DUMMY, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def make_token(user: User) -> str:
    now = datetime.now(UTC)
    # `pw` ties the token to the password: changing it signs every device out.
    claims = {"sub": user.id, "pw": user.password_hash[-12:], "iat": now,
              "exp": now + timedelta(hours=get_settings().jwt_hours)}
    return jwt.encode(claims, get_settings().secret(), algorithm="HS256")


async def user_from_connection(conn: HTTPConnection, db: AsyncSession) -> User | None:
    header = conn.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else conn.cookies.get(COOKIE)
    if not token:
        return None
    try:
        claims = jwt.decode(token, get_settings().secret(), algorithms=["HS256"], options={"require": ["exp", "sub"]})
    except jwt.InvalidTokenError:
        return None
    user = await db.get(User, claims["sub"])
    return user if user and claims.get("pw") == user.password_hash[-12:] else None


def origin_ok(conn: HTTPConnection) -> bool:
    """Block cross-site requests. Non-browser clients send no Origin header."""
    origin = conn.headers.get("origin")
    if origin is None:
        return True
    return origin.rstrip("/") in get_settings().origins or origin.split("://", 1)[-1] == conn.headers.get("host")


DB = Annotated[AsyncSession, Depends(get_db)]


async def current_user(request: Request, db: DB) -> User:
    user = await user_from_connection(request, db)
    if user is None:
        raise HTTPException(401, "Sign in first.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def own_session(session_id: str, user: CurrentUser, db: DB) -> Session:
    session = await db.get(Session, session_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(404, "Session not found.")  # same answer for both: do not reveal ids
    return session


OwnSession = Annotated[Session, Depends(own_session)]


class RateLimiter:
    def __init__(self, limit: int, seconds: int) -> None:
        self.limit, self.seconds = limit, seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now, hits = time.monotonic(), self._hits[key]
        while hits and hits[0] < now - self.seconds:
            hits.popleft()
        if len(hits) >= self.limit:
            raise HTTPException(429, "Too many attempts. Wait a few minutes.")
        hits.append(now)
        if len(self._hits) > 10_000:
            self._hits.clear()
