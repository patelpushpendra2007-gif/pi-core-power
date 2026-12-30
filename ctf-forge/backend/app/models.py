"""Database tables. Works on SQLite (dev) and PostgreSQL (prod)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Index, String, Text, TypeDecorator, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

CATEGORIES = ("web", "crypto", "pwn", "reversing", "forensics", "stego", "osint", "misc")


def new_id() -> str:
    return uuid.uuid4().hex


def now() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """SQLite drops time zones; put UTC back on the way out."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


class Base(DeclarativeBase):
    type_annotation_map = {datetime: UTCDateTime, dict[str, Any]: JSON, list[Any]: JSON}


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    settings: Mapped[dict[str, Any]] = mapped_column(default=dict)
    disclaimer_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=now)


class Session(Base):
    """One challenge: a chat, its files, and its sandbox."""

    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(20), default="misc")
    status: Mapped[str] = mapped_column(String(20), default="idle")  # idle running stopped solved failed
    flag: Mapped[str | None] = mapped_column(Text)
    writeup: Mapped[str | None] = mapped_column(Text)
    agent_state: Mapped[dict[str, Any] | None]  # checkpoint for Resume
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)
    solved_at: Mapped[datetime | None]


class _Owned:
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    created_at: Mapped[datetime] = mapped_column(default=now)


class Message(_Owned, Base):
    __tablename__ = "messages"
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))  # user assistant system
    content: Mapped[str] = mapped_column(Text)


class File(_Owned, Base):
    __tablename__ = "files"
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16), default="triaging")  # triaging ready failed
    triage: Mapped[dict[str, Any] | None]


class Step(_Owned, Base):
    """One Observe -> Hypothesis -> Command -> Result turn of the agent."""

    __tablename__ = "steps"
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), index=True)
    index: Mapped[int]
    tool: Mapped[str] = mapped_column(String(40))
    args: Mapped[dict[str, Any]] = mapped_column(default=dict)
    observation: Mapped[str] = mapped_column(Text, default="")
    hypothesis: Mapped[str] = mapped_column(Text, default="")
    approach: Mapped[str] = mapped_column(String(200), default="")
    output: Mapped[str] = mapped_column(Text, default="")
    ok: Mapped[bool | None]
    exit_code: Mapped[int | None]
    duration_ms: Mapped[int | None]


class Command(_Owned, Base):
    """Audit log: every command that ran in a sandbox, whoever started it.

    session_id is not a foreign key on purpose: deleting a session keeps its audit trail.
    """

    __tablename__ = "commands"
    __table_args__ = (Index("ix_commands_session_created", "session_id", "created_at"),)
    session_id: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    source: Mapped[str] = mapped_column(String(16))  # agent user system
    command: Mapped[str] = mapped_column(Text)
    exit_code: Mapped[int | None]
    duration_ms: Mapped[int | None]
    timed_out: Mapped[bool] = mapped_column(default=False)
    truncated: Mapped[bool] = mapped_column(default=False)
    output_bytes: Mapped[int] = mapped_column(BigInteger, default=0)


class Flag(_Owned, Base):
    __tablename__ = "flags"
    __table_args__ = (UniqueConstraint("session_id", "value"),)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), index=True)
    value: Mapped[str] = mapped_column(String(500))
    source: Mapped[str] = mapped_column(Text)  # which tool output it came from
    accepted: Mapped[bool] = mapped_column(default=False)


class Target(_Owned, Base):
    """A host:port that the user confirmed they may attack. The egress allowlist."""

    __tablename__ = "targets"
    __table_args__ = (UniqueConstraint("session_id", "host", "port"),)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), index=True)
    host: Mapped[str] = mapped_column(String(253))
    port: Mapped[int]
    ip: Mapped[str] = mapped_column(String(45))  # resolved once, then pinned
    alias: Mapped[str] = mapped_column(String(253))  # name that works inside the sandbox
