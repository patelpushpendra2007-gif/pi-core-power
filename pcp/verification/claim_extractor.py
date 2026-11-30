"""Atomic factual claim extraction from draft responses."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pcp.brain.manager import BrainManager


_FACTUAL_HINT = re.compile(
    r"(\b\d{4}\b|\b\d+(?:\.\d+)?%|\b(million|billion|trillion|km|miles|kg|usd|inr|rs)\b|"
    r"\b(is|was|are|were|founded|invented|capital|population|released|president|prime minister|ceo)\b)",
    re.I,
)


class ClaimExtractor:
    """Extracts concise, verifiable factual statements from an answer draft."""

    def __init__(self, brain: BrainManager | None = None) -> None:
        self.brain = brain

    async def extract(self, user_query: str, draft_answer: str, max_claims: int = 4) -> list[str]:
        if not draft_answer.strip():
            return []

        if self.brain is not None and self.brain.has_configured_provider():
            try:
                data = await self.brain.generate_json(
                    messages=[
                        {
                            "role": "user",
                            "content": f"User query: {user_query}\n\nDraft answer:\n{draft_answer}",
                        }
                    ],
                    system_prompt=(
                        "Extract up to 4 atomic, independently verifiable factual claims from the draft answer. "
                        "Skip opinions, greetings, or generic filler."
                    ),
                    schema_hint='{"claims": ["claim 1", "claim 2"]}',
                    role="verifier",
                )
                claims = [str(c).strip() for c in data.get("claims", []) if str(c).strip()]
                if claims:
                    return claims[:max_claims]
            except Exception:
                pass

        return self._heuristic_extract(draft_answer, max_claims=max_claims)

    @staticmethod
    def _heuristic_extract(text: str, max_claims: int = 4) -> list[str]:
        # Strip markdown bullets/fences and split sentences
        cleaned = re.sub(r"```.*?```", " ", text, flags=re.S)
        sentences = re.split(r"(?<=[.!?।])\s+|\n+", cleaned)
        candidates: list[str] = []
        for raw in sentences:
            s = raw.strip(" -*\t")
            if len(s) < 18 or len(s) > 240:
                continue
            if "i'm not sure" in s.lower() or "main 100% sure nahi" in s.lower():
                continue
            if _FACTUAL_HINT.search(s):
                candidates.append(s)
            if len(candidates) >= max_claims:
                break
        return candidates
