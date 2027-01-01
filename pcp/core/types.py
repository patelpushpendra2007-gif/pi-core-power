"""Shared Pydantic data models for Pi Core Power 6.1."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from pcp.tutor.discovery import LearnedLesson


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class RouteIntent(str, Enum):
    """Primary request categories recognized by the PCP Router."""

    CHAT = "chat"
    CODE = "code"
    MATH = "math"
    RESEARCH = "research"
    IMAGE = "image"
    FILE = "file"
    AUTOMATION = "automation"


class LanguageInfo(BaseModel):
    """Detected or configured language details for a turn."""

    code: str = "en"
    name: str = "English"
    native_name: str = "English"
    script: str = "Latin"
    tts_voice: str = "en-IN-NeerjaNeural"
    confidence: float = 1.0


class Attachment(BaseModel):
    """User-supplied file, image, or audio attachment."""

    path: str
    kind: Literal["file", "image", "audio"] = "file"
    filename: str = ""
    mime_type: str = ""
    # On serverless hosts the upload and the chat request can reach different instances, whose
    # temporary disks are not shared. The browser then sends the file back with the message.
    # Never stored or echoed: excluded from every dump.
    data_b64: str = Field(default="", exclude=True, repr=False)


class Message(BaseModel):
    """A single turn or system/tool message in conversation history."""

    role: Literal["user", "assistant", "system", "tool"]
    content: str
    timestamp: str = Field(default_factory=utc_now_iso)
    language: str = "en"
    metadata: dict[str, Any] = Field(default_factory=dict)


class SafetyVerdict(BaseModel):
    """Outcome of the pre- or post-execution Safety Layer."""

    allowed: bool = True
    category: str | None = None
    reason: str = ""
    localized_refusal: str = ""
    confidence: float = 1.0


class RouteDecision(BaseModel):
    """Router classification and execution plan flags."""

    primary_intent: RouteIntent = RouteIntent.CHAT
    secondary_intents: list[RouteIntent] = Field(default_factory=list)
    confidence: float = 0.85
    needs_verification: bool = False
    needs_multi_agent: bool = False
    is_critical: bool = False
    is_emergency: bool = False
    is_ambiguous: bool = False
    clarifying_questions: list[str] = Field(default_factory=list)
    recommended_tools: list[str] = Field(default_factory=list)
    reasoning: str = ""


class SourceCitation(BaseModel):
    """External source verified or consulted during answer generation."""

    title: str
    url: str
    snippet: str = ""
    domain: str = ""


class ClaimCheck(BaseModel):
    """Verification outcome for an individual factual claim."""

    claim: str
    status: Literal["verified", "contradicted", "unverified"] = "unverified"
    evidence: str = ""
    source_url: str = ""


class VerificationReport(BaseModel):
    """Reliability & hallucination analysis produced by the Verification Engine."""

    confidence_score: float = Field(default=0.75, ge=0.0, le=1.0)
    confidence_band: Literal["high", "medium", "low"] = "medium"
    verified_claims: list[ClaimCheck] = Field(default_factory=list)
    contradictions_found: list[str] = Field(default_factory=list)
    self_critique_notes: list[str] = Field(default_factory=list)
    revised: bool = False
    uncertain: bool = False
    sources: list[SourceCitation] = Field(default_factory=list)
    summary: str = ""


class MemoryItem(BaseModel):
    """A persisted long-term memory entry."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    user_id: str = "default"
    content: str
    category: str = "preference"
    consent_type: Literal["explicit", "approved_prompt"] = "explicit"
    created_at: str = Field(default_factory=utc_now_iso)
    score: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryProposal(BaseModel):
    """Pending memory waiting for explicit user permission before saving."""

    proposal_id: str = Field(default_factory=lambda: str(uuid4())[:12])
    user_id: str = "default"
    content: str
    category: str = "preference"
    reason: str = ""
    prompt_text: str = ""


class ToolCallTrace(BaseModel):
    """Structured telemetry for a single tool invocation."""

    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    success: bool = True
    output_preview: str = ""
    error: str = ""
    duration_ms: int = 0
    artifacts: list[str] = Field(default_factory=list)


class AgentStep(BaseModel):
    """Structured telemetry for an agent step in Multi-Agent Mode."""

    agent_name: Literal["Planner", "Researcher", "Coder", "Critic", "Coding agent", "Browser agent", "CTF solver"]
    action: str
    output: str
    status: Literal["completed", "revised", "failed"] = "completed"
    duration_ms: int = 0


class AgentTaskProgress(BaseModel):
    """Live status for a planned workspace task."""

    step_id: int
    assigned_agent: str
    task: str
    status: Literal["pending", "running", "completed", "failed"] = "pending"
    attempts: int = 0
    error: str = ""


class WorkspaceChange(BaseModel):
    """A workspace file edit and its unified diff for the Artifacts drawer."""

    path: str
    content: str
    diff: str


class TutorHint(BaseModel):
    """A personal topic prediction for the current question only."""

    topic: str = Field(pattern=r"^(?:[a-z_]{1,32}|learned_[0-9a-f]{20})$")
    confirmed: bool = Field(default=False, strict=True)
    lesson: LearnedLesson | None = None
    source: Literal["exact", "weights"] | None = None


class TutorFeedback(BaseModel):
    topic: str
    personal: bool
    can_learn: bool
    titles: dict[str, str]
    lesson: LearnedLesson | None = None


class PracticeExample(BaseModel):
    """Numeric operands for one browser-side calculation and the server's answer."""

    kind: Literal["box", "grid", "rem", "em", "percent", "vw", "resize", "hex", "rgb",
                  "http", "utf8", "length", "form", "json", "cache"]
    values: list[int | float] = Field(min_length=1, max_length=120)
    result: str


class PCPResponse(BaseModel):
    """Complete structured output returned by PCP 6.1."""

    answer: str
    session_id: str
    language: LanguageInfo = Field(default_factory=LanguageInfo)
    route: RouteDecision = Field(default_factory=RouteDecision)
    verification: VerificationReport | None = None
    safety: SafetyVerdict = Field(default_factory=SafetyVerdict)
    clarification_needed: bool = False
    clarifying_questions: list[str] = Field(default_factory=list)
    pending_memory_proposals: list[MemoryProposal] = Field(default_factory=list)
    tool_traces: list[ToolCallTrace] = Field(default_factory=list)
    agent_steps: list[AgentStep] = Field(default_factory=list)
    task_checklist: list[AgentTaskProgress] = Field(default_factory=list)
    workspace_changes: list[WorkspaceChange] = Field(default_factory=list)
    artifacts: list[str] = Field(default_factory=list)
    internal_thinking: str = ""
    thinking_seconds: float = 0.0
    sources: list[SourceCitation] = Field(default_factory=list)
    model_used: str = ""
    provider_used: str = ""
    model_requested: str = ""
    skills_used: list[str] = Field(default_factory=list)
    practice_example: PracticeExample | None = None
    tutor_feedback: TutorFeedback | None = None
    chat_learning: dict[str, Any] | None = None
    latency_ms: int = 0
    ttft_ms: int = 0
