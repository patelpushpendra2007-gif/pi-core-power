"""Who is making the current request, and what they may use.

The CLI, local tests and signed-in owners have full access. Anonymous visitors of a
hosted deployment are guests: they can chat, but tools that touch files, run code,
or reach private data are refused in the tool registry itself, so no agent or prompt
can hand a guest more than this module allows.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass

GUEST_TOOL_CATEGORIES = frozenset({"web", "api", "ctf", "skills"})


@dataclass(frozen=True)
class Access:
    owner: bool = True
    guest_id: str = ""
    local: bool = False


OWNER = Access(owner=True, local=True)
_current: ContextVar[Access] = ContextVar("pcp_access", default=OWNER)


def current_access() -> Access:
    return _current.get()


def set_access(access: Access) -> Token[Access]:
    return _current.set(access)


def reset_access(token: Token[Access]) -> None:
    _current.reset(token)


def tool_allowed(category: str) -> bool:
    return current_access().owner or category in GUEST_TOOL_CATEGORIES
