"""Shared workspace state and base class for Multi-Agent Mode."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pcp.core.types import (
    AgentStep,
    Attachment,
    LanguageInfo,
    MemoryItem,
    SourceCitation,
    ToolCallTrace,
    WorkspaceChange,
)


@dataclass
class PlanItem:
    step_id: int
    assigned_agent: str  # "Researcher" | "Coder"
    task: str
    done: bool = False
    status: Literal["pending", "running", "completed", "failed"] = "pending"
    attempts: int = 0
    error: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "step_id": self.step_id,
            "assigned_agent": self.assigned_agent,
            "task": self.task,
            "status": self.status,
            "attempts": self.attempts,
            "error": self.error,
        }


@dataclass
class SharedTaskState:
    """Blackboard shared across Planner, Researcher, Coder, and Critic agents."""

    user_query: str
    language: LanguageInfo
    attachments: list[Attachment] = field(default_factory=list)
    memories: list[MemoryItem] = field(default_factory=list)
    workspace_rules: str = ""
    plan_items: list[PlanItem] = field(default_factory=list)
    research_notes: list[str] = field(default_factory=list)
    code_outputs: list[str] = field(default_factory=list)
    sources: list[SourceCitation] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    workspace_changes: list[WorkspaceChange] = field(default_factory=list)
    tool_traces: list[ToolCallTrace] = field(default_factory=list)
    agent_steps: list[AgentStep] = field(default_factory=list)
    critique_feedback: list[str] = field(default_factory=list)
    draft_answer: str = ""
    internal_thinking: str = ""
