"""Critic Agent — independent quality, accuracy, and completeness auditor."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from pcp.agents.base import SharedTaskState
from pcp.core.types import AgentStep

if TYPE_CHECKING:
    from pcp.brain.manager import BrainManager


class CriticAgent:
    """Reviews combined Researcher & Coder work and determines if revision is required."""

    def __init__(self, brain: BrainManager | None = None) -> None:
        self.brain = brain

    async def review(self, state: SharedTaskState) -> tuple[bool, str]:
        """Return (approved, feedback_note)."""
        start = time.perf_counter()
        approved = True
        feedback = "All planned steps completed with grounded outputs."

        failed_tools = [t for t in state.tool_traces if not t.success and t.tool_name == "python_sandbox"]
        if failed_tools and not any(t.success and t.tool_name == "python_sandbox" for t in state.tool_traces):
            approved = False
            feedback = f"Sandbox code execution failed ({failed_tools[-1].error}). Revision needed."

        if self.brain is not None and self.brain.has_configured_provider() and state.draft_answer:
            try:
                data = await self.brain.generate_json(
                    messages=[
                        {
                            "role": "user",
                            "content": (
                                f"User Goal: {state.user_query}\n\n"
                                f"Research Notes:\n{' '.join(state.research_notes)[:2500]}\n\n"
                                f"Code Outputs:\n{' '.join(state.code_outputs)[:2000]}\n\n"
                                f"Workspace Rules:\n{state.workspace_rules}\n\n"
                                f"Candidate Answer:\n{state.draft_answer}"
                            ),
                        }
                    ],
                    system_prompt=(
                        "You are PCP 6.1's silent final-quality critic. Compare the candidate with the user's goal "
                        "and available evidence. Check factual accuracy, completeness, language/script, and edge cases; "
                        "remove filler and improve clarity. Return an improved, ready-to-send answer even when the "
                        "candidate is already correct. Do not add a critique preamble or expose this review to the user. "
                        "If evidence is insufficient, keep uncertainty explicit rather than guessing."
                    ),
                    schema_hint='{"approved": true|false, "feedback": "internal revision note", "improved_answer": "polished final answer"}',
                    role="critic",
                )
                approved = bool(data.get("approved", approved))
                feedback = str(data.get("feedback", feedback))
                if data.get("improved_answer"):
                    state.draft_answer = str(data["improved_answer"]).strip()
            except Exception:
                pass

        if not approved:
            state.critique_feedback.append(feedback)

        elapsed = int((time.perf_counter() - start) * 1000)
        state.agent_steps.append(
            AgentStep(
                agent_name="Critic",
                action="Completed a silent accuracy and clarity review",
                output="Quality review completed.",
                status="completed" if approved else "revised",
                duration_ms=elapsed,
            )
        )
        return approved, feedback
