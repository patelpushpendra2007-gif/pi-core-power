"""Request and response bodies."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from .agent.flags import DEFAULT_FORMATS, compile_format

Category = Literal["web", "crypto", "pwn", "reversing", "forensics", "stego", "osint", "misc"]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)


class UserSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")
    model_profile: str = ""  # empty = the default in llm.yaml
    flag_formats: list[str] = Field(default_factory=lambda: list(DEFAULT_FORMATS), min_length=1, max_length=10)
    max_steps: int = Field(25, ge=1, le=100)
    command_timeout: int = Field(60, ge=5, le=600)
    default_targets: list[str] = Field(default_factory=list, max_length=5)
    theme: Literal["dark", "light"] = "dark"

    @field_validator("flag_formats")
    @classmethod
    def _formats(cls, value: list[str]) -> list[str]:
        for fmt in value:
            try:
                compile_format(fmt)
            except Exception as exc:
                raise ValueError(f"{fmt}: {exc}") from exc
        return value

    @field_validator("default_targets")
    @classmethod
    def _targets(cls, value: list[str]) -> list[str]:
        from .sandbox.base import SandboxError
        from .sandbox.targets import parse
        try:
            return ["{}:{}".format(*parse(t)) for t in value]
        except SandboxError as exc:
            raise ValueError(str(exc)) from exc


class UserOut(Out):
    id: str
    email: str
    disclaimer_at: datetime | None
    settings: UserSettings


class SessionIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    category: Category = "misc"


class SessionPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    category: Category | None = None


class SessionOut(Out):
    id: str
    title: str
    category: str
    status: str
    flag: str | None
    created_at: datetime
    updated_at: datetime
    solved_at: datetime | None


class MessageOut(Out):
    id: str
    role: str
    content: str
    created_at: datetime


class FileOut(Out):
    id: str
    name: str
    size: int
    sha256: str
    status: str
    triage: dict[str, Any] | None
    created_at: datetime


class StepOut(Out):
    id: str
    index: int
    tool: str
    args: dict[str, Any]
    observation: str
    hypothesis: str
    approach: str
    output: str
    ok: bool | None
    exit_code: int | None
    duration_ms: int | None
    created_at: datetime


class FlagOut(Out):
    value: str
    source: str
    accepted: bool
    created_at: datetime


class TargetOut(Out):
    id: str
    host: str
    port: int
    ip: str
    alias: str


class CommandOut(Out):
    id: str
    source: str
    command: str
    exit_code: int | None
    duration_ms: int | None
    timed_out: bool
    truncated: bool
    output_bytes: int
    created_at: datetime


class SessionDetail(BaseModel):
    session: SessionOut
    messages: list[MessageOut]
    steps: list[StepOut]
    files: list[FileOut]
    flags: list[FlagOut]
    targets: list[TargetOut]
    has_writeup: bool
    can_resume: bool
    sandbox_running: bool


class Prompt(BaseModel):
    content: str = Field(min_length=1, max_length=20000)
    mode: Literal["solve", "chat"] = "solve"


class TargetIn(BaseModel):
    address: str = Field(max_length=300)
    authorized: bool

    @field_validator("authorized")
    @classmethod
    def _confirmed(cls, value: bool) -> bool:
        if not value:
            raise ValueError("Confirm that you are authorized to test this target.")
        return value


class UploadIn(BaseModel):
    name: str = Field(min_length=1, max_length=1000)
    size: int = Field(ge=0)


class UploadOut(BaseModel):
    id: str
    chunk_bytes: int
    chunks: int
    received: list[int]
