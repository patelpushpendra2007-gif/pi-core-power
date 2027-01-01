"""Authentication, guest limits and browser protections for the HTTP API."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import time
from collections import deque
from http.cookies import CookieError, SimpleCookie
from typing import Any
from urllib.parse import urlparse

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from pcp.core.access import Access, reset_access, set_access

OWNER_COOKIE = "pcp_owner"
GUEST_COOKIE = "pcp_guest"
SESSION_SECONDS = 12 * 60 * 60
MIN_TOKEN_LENGTH = 16

_ANY_METHOD = {"/api/auth/login", "/api/auth/logout", "/api/auth/status"}
_PUBLIC_READS = {
    "/api/health",
    "/api/languages",
    "/api/tools",
    "/api/skills",
    "/api/config/model",
    "/api/capabilities",
}
_GUEST_CHAT = {"/api/chat", "/api/chat/stream"}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class RateLimiter:
    """Sliding-window limiter held in process memory.

    Serverless hosts run several processes, so each one keeps its own count. Set a
    spending cap with the model provider as well.
    """

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str, limit: int, window_seconds: float) -> bool:
        now = time.monotonic()
        if len(self._hits) > 10_000:
            self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < 86_400}
        hits = self._hits.setdefault(key, deque())
        while hits and now - hits[0] >= window_seconds:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True


class AccessPolicy:
    """Decides whether a request comes from the owner or from a guest."""

    def __init__(self) -> None:
        self.token = os.getenv("PCP_ACCESS_TOKEN", "").strip()
        if self.token and len(self.token) < MIN_TOKEN_LENGTH:
            raise RuntimeError(f"PCP_ACCESS_TOKEN must be at least {MIN_TOKEN_LENGTH} characters long.")
        self.hosted = bool(os.getenv("VERCEL"))
        self.guest_chat = os.getenv("PCP_GUEST_CHAT", "on").strip().lower() not in {"off", "0", "false", "no"}
        self.per_minute = _env_int("PCP_GUEST_CHAT_PER_MINUTE", 6)
        self.per_day = _env_int("PCP_GUEST_CHAT_PER_DAY", 60)
        self.limiter = RateLimiter()

    def make_session(self) -> str:
        expires = str(int(time.time()) + SESSION_SECONDS)
        return f"{expires}.{self._sign(expires)}"

    def valid_session(self, value: str) -> bool:
        expires, _, signature = value.partition(".")
        if not self.token or not expires.isascii() or not expires.isdigit():
            return False
        return _same(signature, self._sign(expires)) and int(expires) > time.time()

    def valid_token(self, value: str) -> bool:
        return bool(self.token) and _same(value, self.token)

    def _sign(self, value: str) -> str:
        return hmac.new(self.token.encode(), f"pcp-session:{value}".encode(), hashlib.sha256).hexdigest()

    def client_key(self, scope: Scope, headers: Headers) -> str:
        if self.hosted:
            # Vercel sets this header itself and overwrites a value sent by the visitor.
            forwarded = headers.get("x-real-ip") or headers.get("x-forwarded-for", "").split(",")[0]
            if forwarded.strip():
                return forwarded.strip()
        return (scope.get("client") or ("unknown", 0))[0]

    def is_owner(self, scope: Scope, headers: Headers, cookies: dict[str, str]) -> bool:
        if self.token:
            scheme, _, supplied = headers.get("authorization", "").partition(" ")
            if scheme.lower() == "bearer" and self.valid_token(supplied.strip()):
                return True
            return self.valid_session(cookies.get(OWNER_COOKIE, "")) and same_origin(headers)
        return self.is_local(scope, headers)

    def is_local(self, scope: Scope, headers: Headers) -> bool:
        """Trust the person at this computer, but not a proxy or a website they have open."""
        if self.hosted or any(h in headers for h in ("x-forwarded-for", "forwarded", "x-real-ip")):
            return False
        try:
            loopback = ipaddress.ip_address((scope.get("client") or ("", 0))[0]).is_loopback
        except ValueError:
            return False
        return loopback and _hostname(headers.get("host", "")) in _LOCAL_HOSTS and same_origin(headers)


class SecurityMiddleware:
    """Applies the access policy before any route runs."""

    def __init__(self, app: ASGIApp, policy: AccessPolicy) -> None:
        self.app = app
        self.policy = policy

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        cookies = _cookies(headers)
        path = scope["path"].rstrip("/") or "/"
        method = scope["method"]
        owner = self.policy.is_owner(scope, headers, cookies)
        client = self.policy.client_key(scope, headers)

        guest_id = cookies.get(GUEST_COOKIE, "")
        new_guest = False
        if not owner and not re.fullmatch(r"[0-9a-f]{32}", guest_id):
            guest_id = secrets.token_hex(16)
            new_guest = path in _GUEST_CHAT

        refusal: tuple[int, str] | None = None
        if path.startswith("/api") and not owner:
            refusal = self._check_guest(path, method, client)
        if refusal is None and path == "/api/auth/login":
            if not self.policy.limiter.allow(f"login:{client}", 5, 300):
                refusal = (429, "Too many sign-in attempts. Try again in five minutes.")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                out.setdefault("X-Content-Type-Options", "nosniff")
                out.setdefault("X-Frame-Options", "DENY")
                out.setdefault("Referrer-Policy", "same-origin")
                if path.startswith("/api"):
                    out.setdefault("Cache-Control", "no-store")
                if new_guest:
                    out.append("set-cookie", cookie_header(GUEST_COOKIE, guest_id, 86_400, self.policy.hosted))
            await send(message)

        if refusal is not None:
            await _send_json(send_with_headers, *refusal)
            return

        access = (Access(owner=True, local=self.policy.is_local(scope, headers))
                  if owner else Access(owner=False, guest_id=guest_id))
        reset = set_access(access)
        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            reset_access(reset)

    def _check_guest(self, path: str, method: str, client: str) -> tuple[int, str] | None:
        if path in _ANY_METHOD or (path in _PUBLIC_READS and method in {"GET", "HEAD"}):
            return None
        if path in {"/api/tutor/sync", "/api/chat/learning"} and method == "POST" and self.policy.guest_chat:
            # This route authenticates a separate, limited learning profile.
            return None
        if path in _GUEST_CHAT and self.policy.guest_chat:
            limiter = self.policy.limiter
            if limiter.allow(f"minute:{client}", self.policy.per_minute, 60) and limiter.allow(
                f"day:{client}", self.policy.per_day, 86_400
            ):
                return None
            return 429, "Guest message limit reached. Try again later, or sign in as the owner."
        if self.policy.token:
            return 401, "Sign in as the owner to use this feature."
        return 403, "This feature is off for visitors. The owner can set PCP_ACCESS_TOKEN and sign in to use it."


def same_origin(headers: Headers) -> bool:
    """Refuse browser requests that another website started."""
    if headers.get("sec-fetch-site", "same-origin") not in {"same-origin", "none"}:
        return False
    origin = headers.get("origin")
    return origin is None or urlparse(origin).netloc.lower() == headers.get("host", "").lower()


def cookie_header(name: str, value: str, max_age: int, secure: bool) -> str:
    parts = [f"{name}={value}", "Path=/", f"Max-Age={max_age}", "HttpOnly", "SameSite=Strict"]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


def _same(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode(), right.encode())


def _hostname(host: str) -> str:
    try:
        return (urlparse(f"//{host}").hostname or "").lower()
    except ValueError:
        return ""


def _cookies(headers: Headers) -> dict[str, str]:
    jar: SimpleCookie = SimpleCookie()
    try:
        jar.load(headers.get("cookie", ""))
    except CookieError:
        return {}
    return {key: morsel.value for key, morsel in jar.items()}


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, "") or default))
    except ValueError:
        return default


async def _send_json(send: Any, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
    })
    await send({"type": "http.response.body", "body": body})
