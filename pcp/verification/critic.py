"""Self-Critique loop detecting logical flaws, unsupported claims, and math errors."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pcp.brain.manager import BrainManager
    from pcp.tools.registry import ToolRegistry


@dataclass
class CritiqueResult:
    issues: list[str] = field(default_factory=list)
    needs_revision: bool = False
    revised_answer: str | None = None
    notes: list[str] = field(default_factory=list)


_INLINE_ARITH = re.compile(r"\b(\d+(?:\.\d+)?)\s*([\+\-\*/])\s*(\d+(?:\.\d+)?)\s*=\s*(\d+(?:\.\d+)?)\b")


class SelfCritique:
    """Runs an internal self-check & correction pass before delivering answers."""

    def __init__(self, brain: BrainManager | None = None, tools: ToolRegistry | None = None) -> None:
        self.brain = brain
        self.tools = tools

    async def critique_and_fix(
        self,
        user_query: str,
        draft_answer: str,
        tool_evidence: str = "",
        lang_code: str = "en",
    ) -> CritiqueResult:
        issues: list[str] = []
        notes: list[str] = []
        revised = draft_answer

        # 1. Deterministic arithmetic sanity check on equations printed inside draft
        for m in _INLINE_ARITH.finditer(draft_answer):
            a, op, b, claimed = float(m.group(1)), m.group(2), float(m.group(3)), float(m.group(4))
            actual = _calc(a, op, b)
            if actual is not None and abs(actual - claimed) > 1e-6:
                issues.append(f"Arithmetic mismatch detected: {m.group(0)} (actual={actual:g})")
                revised = revised.replace(m.group(0), f"{m.group(1)} {op} {m.group(3)} = {actual:g}")

        if issues:
            notes.append("Corrected inline arithmetic mismatch via self-critique.")

        # 2. LLM self-critique when Brain is configured
        if self.brain is not None and self.brain.has_configured_provider() and draft_answer.strip():
            try:
                data = await self.brain.generate_json(
                    messages=[
                        {
                            "role": "user",
                            "content": (
                                f"User Query: {user_query}\n\n"
                                f"Tool/Source Evidence:\n{tool_evidence or '(none)'}\n\n"
                                f"Draft Answer:\n{revised}"
                            ),
                        }
                    ],
                    system_prompt=(
                        "You are PCP 6.1's Self-Critique Reviewer. Check the draft answer for:\n"
                        "1) Fabricated facts, URLs, or numbers not present in evidence.\n"
                        "2) Contradictions with tool evidence.\n"
                        "3) Missing uncertainty disclosure if evidence is incomplete.\n"
                        "4) Directness and clarity in the user's language.\n"
                        "If revisions are needed, provide a clean corrected 'revised_answer'."
                    ),
                    schema_hint=(
                        '{"has_issues": false, "issues": ["..."], "revised_answer": "..."}'
                    ),
                    role="critic",
                )
                llm_issues = [str(i) for i in data.get("issues", []) if str(i).strip()]
                if data.get("has_issues") and data.get("revised_answer"):
                    issues.extend(llm_issues)
                    revised = str(data["revised_answer"]).strip()
                    notes.append("Self-critique revised draft to fix identified flaws.")
                elif not llm_issues:
                    notes.append("Self-critique passed with no logical or factual issues.")
            except Exception:
                notes.append("Deterministic self-critique completed.")
        else:
            if not issues:
                notes.append("Deterministic self-critique passed.")

        return CritiqueResult(
            issues=issues,
            needs_revision=bool(issues),
            revised_answer=revised if revised != draft_answer else None,
            notes=notes,
        )


def _calc(a: float, op: str, b: float) -> float | None:
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if op == "/" and b != 0:
        return a / b
    return None
