"""Planner Agent — decomposes complex requests into structured agent assignments."""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

from pcp.agents.base import PlanItem, SharedTaskState
from pcp.core.types import AgentStep

if TYPE_CHECKING:
    from pcp.brain.manager import BrainManager


class PlannerAgent:
    """Creates an ordered execution plan assigning Researcher and Coder steps."""

    def __init__(self, brain: BrainManager | None = None) -> None:
        self.brain = brain

    async def plan(self, state: SharedTaskState, max_steps: int = 6) -> list[PlanItem]:
        start = time.perf_counter()
        items: list[PlanItem] = []

        if self.brain is not None and self.brain.has_configured_provider():
            try:
                rules = (
                    f"\n\nPersistent Workspace Rules:\n{state.workspace_rules}"
                    if state.workspace_rules
                    else ""
                )
                data = await self.brain.generate_json(
                    messages=[{"role": "user", "content": state.user_query}],
                    system_prompt=(
                        "You are the Planner Agent in PCP 6.1. Create only steps that materially help complete the "
                        "user's request. Assign Researcher only when the user explicitly needs current/external "
                        "research, citations, or uploaded-file analysis; never search for ordinary conversation or "
                        "general advice. Assign Coder only for code, calculations, or explicit artifact/file creation. "
                        "A straightforward chat/advisory request may return an empty steps list. "
                        f"Coder steps may include workspace-safe edits and sandbox testing.{rules}"
                    ),
                    schema_hint='{"steps": [{"assigned_agent": "Researcher|Coder", "task": "..."}]}',
                    role="planner",
                )
                for idx, raw in enumerate(data.get("steps", [])[:max_steps], start=1):
                    agent = str(raw.get("assigned_agent", "Researcher"))
                    if agent not in ("Researcher", "Coder"):
                        agent = "Researcher"
                    items.append(PlanItem(step_id=idx, assigned_agent=agent, task=str(raw.get("task", ""))))
            except Exception:
                items = []

        heuristic_items = self._heuristic_plan(state)
        if not heuristic_items:
            items = []
        elif not items:
            items = heuristic_items

        state.plan_items = items
        elapsed = int((time.perf_counter() - start) * 1000)
        plan_text = "\n".join(f"{p.step_id}. [{p.assigned_agent}] {p.task}" for p in items)
        state.agent_steps.append(
            AgentStep(
                agent_name="Planner",
                action="Decomposed request into execution plan",
                output=plan_text,
                status="completed",
                duration_ms=elapsed,
            )
        )
        return items

    @staticmethod
    def _heuristic_plan(state: SharedTaskState) -> list[PlanItem]:
        q = state.user_query
        items: list[PlanItem] = []
        idx = 1

        needs_research = bool(
            re.search(
                r"(https?://\S+|\b(research|find|search|latest|recent|current|news|verify|weather|fx|map|sources|cite|browser|webpage|screenshot)\b)",
                q,
                re.I,
            )
            or state.attachments
        )
        needs_code = bool(
            re.search(
                r"\b(code|python|script|calculate|solve|chart|plot|csv|excel|xlsx|pdf|docx|"
                r"automate|build|test|implement|edit|modify|refactor|fix|bug|workspace|codebase)\b",
                q,
                re.I,
            )
        )

        if needs_research:
            items.append(
                PlanItem(
                    step_id=idx,
                    assigned_agent="Researcher",
                    task=f"Gather requested external facts or inspect the provided attachment for: {q}",
                )
            )
            idx += 1
        if needs_code:
            items.append(
                PlanItem(
                    step_id=idx,
                    assigned_agent="Coder",
                    task=f"Compute, write/test code in Python sandbox, or generate requested artifacts for: {q}",
                )
            )
        return items
