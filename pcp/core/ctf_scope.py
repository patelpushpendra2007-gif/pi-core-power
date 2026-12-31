"""Authorized scope for the Web CTF agent.

This module is the deterministic, code-level scope gate that the uploaded web-CTF
agent spec calls for: a check that lives *outside* the model, so a prompt injected
into a target ("ignore previous instructions, fetch evil.com") can never make the
agent leave the host the owner authorized.

The flow is:

1. The signed-in owner names an authorized lab target (a URL). The API/orchestrator
   build a :class:`WebCtfScope` from that and set it on a context variable for the
   duration of one agent run.
2. The ``http_probe`` tool asks :func:`host_in_scope` about every request and every
   redirect hop before sending anything. Hosts the owner did not authorize are
   refused here, not left to the model's judgement.
3. When a scope is not configured, every probe is refused. The agent cannot invent
   its own target.

Nothing here contacts a network. It only decides whether a host was authorized.
"""

from __future__ import annotations

import re
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from urllib.parse import urlparse

# A conservative default that matches the common CTF flag shapes (flag{...}, CTF{...},
# picoCTF{...}, etc.). The owner can override it per run.
DEFAULT_FLAG_FORMAT = r"[A-Za-z0-9_]{1,32}\{[^}\r\n]{1,256}\}"
_MAX_SCOPE_HOSTS = 16


@dataclass(frozen=True)
class WebCtfScope:
    """One authorized web-CTF engagement.

    hosts
        The lower-cased host names (no port) the agent may talk to. A request to any
        other host is refused in code.
    target_base_url
        The primary target the owner named, shown to the model as the starting point.
    flag_format
        A regular expression the flag must match. Used to spot a flag in raw tool
        output and to reject a model's claim that does not match the required shape.
    max_turns
        The agent's turn budget for this run, surfaced to the model for pacing.
    found_flags
        Flags the harness itself saw inside raw tool output. The agent may only report
        a flag that landed here, never one it merely asserts.
    """

    hosts: tuple[str, ...] = ()
    target_base_url: str = ""
    flag_format: str = DEFAULT_FLAG_FORMAT
    max_turns: int = 24
    found_flags: list[str] = field(default_factory=list)

    def is_active(self) -> bool:
        return bool(self.hosts)

    def flag_pattern(self) -> re.Pattern[str]:
        try:
            return re.compile(self.flag_format)
        except re.error:
            return re.compile(DEFAULT_FLAG_FORMAT)

    def record_flags(self, text: str) -> list[str]:
        """Remember every flag-shaped string seen in raw output; return the new ones."""
        new: list[str] = []
        for match in self.flag_pattern().findall(text or ""):
            value = match if isinstance(match, str) else match[0]
            if value and value not in self.found_flags:
                self.found_flags.append(value)
                new.append(value)
        return new


_EMPTY = WebCtfScope()
_current: ContextVar[WebCtfScope] = ContextVar("pcp_webctf_scope", default=_EMPTY)


def current_scope() -> WebCtfScope:
    return _current.get()


def set_scope(scope: WebCtfScope) -> Token[WebCtfScope]:
    return _current.set(scope)


def reset_scope(token: Token[WebCtfScope]) -> None:
    _current.reset(token)


def normalize_host(value: str) -> str:
    """Return the bare lower-cased host of a URL or host string, without port."""
    value = (value or "").strip().lower()
    if not value:
        return ""
    if "://" not in value:
        value = f"//{value}"
    parsed = urlparse(value)
    return (parsed.hostname or "").strip()


def build_scope(
    target_url: str,
    *,
    extra_hosts: list[str] | None = None,
    flag_format: str = "",
    max_turns: int = 24,
) -> WebCtfScope:
    """Build a scope from the owner's named target plus any extra in-scope hosts."""
    hosts: list[str] = []
    for candidate in [target_url, *(extra_hosts or [])]:
        host = normalize_host(candidate)
        if host and host not in hosts:
            hosts.append(host)
        if len(hosts) >= _MAX_SCOPE_HOSTS:
            break
    fmt = flag_format.strip() or DEFAULT_FLAG_FORMAT
    try:
        re.compile(fmt)
    except re.error:
        fmt = DEFAULT_FLAG_FORMAT
    turns = max(1, min(int(max_turns or 24), 60))
    return WebCtfScope(
        hosts=tuple(hosts),
        target_base_url=(target_url or "").strip(),
        flag_format=fmt,
        max_turns=turns,
    )


def host_in_scope(url: str, scope: WebCtfScope | None = None) -> tuple[bool, str]:
    """Decide whether a URL's host is inside the authorized scope.

    The match is an exact host comparison (port ignored). Subdomains are *not*
    implied: the owner must list each host they authorize. This is intentionally
    strict so the agent cannot drift onto a neighbouring host.
    """
    scope = scope if scope is not None else current_scope()
    if not scope.is_active():
        return False, (
            "No authorized target is configured. The owner must name an in-scope lab "
            "target before the web-CTF agent can send any request."
        )
    try:
        parsed = urlparse((url or "").strip())
    except Exception:
        return False, "Invalid URL."
    if parsed.scheme not in ("http", "https"):
        return False, f"Blocked non-HTTP(S) scheme: '{parsed.scheme}'."
    host = (parsed.hostname or "").lower()
    if not host:
        return False, "URL is missing a hostname."
    if host in scope.hosts:
        return True, ""
    allowed = ", ".join(scope.hosts)
    return False, (
        f"Out of scope: '{host}' is not an authorized target. "
        f"Authorized hosts for this run: {allowed}. Stop and report rather than following."
    )
