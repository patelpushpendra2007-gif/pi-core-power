"""Full Verification Engine: Self-Check -> Web Cross-Check -> Hallucination Detector -> Confidence Score."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from pcp.core.language import localized_uncertainty_prefix
from pcp.core.types import (
    ClaimCheck,
    SourceCitation,
    ToolCallTrace,
    VerificationReport,
)
from pcp.verification.claim_extractor import ClaimExtractor
from pcp.verification.critic import SelfCritique

if TYPE_CHECKING:
    from pcp.brain.manager import BrainManager
    from pcp.config.loader import PCPConfig
    from pcp.tools.registry import ToolRegistry


class VerificationEngine:
    """Verifies draft answers, catches hallucinations, cross-checks web sources, and scores reliability."""

    def __init__(self, config: PCPConfig, brain: BrainManager | None, tools: ToolRegistry) -> None:
        self.config = config
        self.brain = brain
        self.tools = tools
        self.extractor = ClaimExtractor(brain=brain)
        self.critic = SelfCritique(brain=brain, tools=tools)

    async def verify(
        self,
        user_query: str,
        draft_answer: str,
        existing_sources: list[SourceCitation] | None = None,
        tool_traces: list[ToolCallTrace] | None = None,
        enable_web_crosscheck: bool = True,
        lang_code: str = "en",
        quick: bool = False,
    ) -> tuple[str, VerificationReport]:
        """Execute full verification pipeline and return (final_answer, VerificationReport)."""
        ver_cfg = self.config.settings.verification
        sources: list[SourceCitation] = list(existing_sources or [])
        tool_traces = tool_traces or []

        evidence_text = _format_sources_text(sources)

        # Stage 1: Self-Critique Loop
        current_answer = draft_answer
        critique_notes: list[str] = []
        revised = False

        if ver_cfg.enable_self_critique and not quick:
            critique = await self.critic.critique_and_fix(
                user_query=user_query,
                draft_answer=current_answer,
                tool_evidence=evidence_text,
                lang_code=lang_code,
            )
            critique_notes.extend(critique.notes)
            if critique.revised_answer:
                current_answer = critique.revised_answer
                revised = True

        # Stage 2: Extract factual claims
        extractor = ClaimExtractor(brain=None) if quick else self.extractor
        claims = await extractor.extract(
            user_query=user_query,
            draft_answer=current_answer,
            max_claims=1 if quick else ver_cfg.max_search_queries_per_check,
        )

        # Stage 3: Cross-check with Web Search when factual claims exist & web verification is active
        if enable_web_crosscheck and claims and (not sources or ver_cfg.auto_web_crosscheck_for_research):
            for query_claim in claims[: 1 if quick else ver_cfg.max_search_queries_per_check]:
                search_res, trace = await self.tools.invoke(
                    "web_search", query=query_claim, max_results=2 if quick else 3
                )
                tool_traces.append(trace)
                if search_res.success and search_res.sources:
                    for src in search_res.sources:
                        if src.url and all(existing.url != src.url for existing in sources):
                            sources.append(src)

        # Stage 4: Claim-level Hallucination & Contradiction Detection
        claim_checks: list[ClaimCheck] = []
        contradictions: list[str] = []

        if claims:
            claim_checks = await self._judge_claims(claims, sources, use_llm=not quick)
            unverified_claims = [check.claim for check in claim_checks if check.status == "unverified"]
            if enable_web_crosscheck and unverified_claims and not quick:
                for claim in unverified_claims[: ver_cfg.max_search_queries_per_check]:
                    search_res, trace = await self.tools.invoke("web_search", query=claim, max_results=3)
                    tool_traces.append(trace)
                    if search_res.success:
                        for src in search_res.sources:
                            if src.url and all(existing.url != src.url for existing in sources):
                                sources.append(src)
                claim_checks = await self._judge_claims(claims, sources)

            for chk in claim_checks:
                if chk.status == "contradicted":
                    contradictions.append(f"Contradiction for '{chk.claim}': {chk.evidence}")

        # Stage 5: Revise if contradictions found and Brain is configured
        if contradictions and not quick and self.brain is not None and self.brain.has_configured_provider():
            try:
                fixed = await self.brain.generate(
                    messages=[
                        {
                            "role": "user",
                            "content": (
                                f"Original question: {user_query}\n\n"
                                f"Previous draft:\n{current_answer}\n\n"
                                f"Detected contradictions:\n" + "\n".join(contradictions) + "\n\n"
                                f"Verified sources:\n{_format_sources_text(sources)}\n\n"
                                "Rewrite the answer accurately using ONLY verified evidence. "
                                "If any part remains unverified, clearly state \"I'm not sure\"."
                            ),
                        }
                    ],
                    system_prompt=f"Respond clearly in language code '{lang_code}'. Never fabricate facts.",
                    role="verifier",
                )
                if fixed.content.strip():
                    current_answer = fixed.content.strip()
                    revised = True
                    critique_notes.append("Verification Engine revised draft to resolve factual contradiction.")
            except Exception:
                pass

        # Stage 6: Compute Calibrated Reliability / Confidence Score
        score = self._compute_confidence(
            claim_checks=claim_checks,
            sources=sources,
            tool_traces=tool_traces,
            contradictions=contradictions,
            draft_answer=current_answer,
        )

        if score >= ver_cfg.high_confidence_threshold:
            band = "high"
        elif score >= ver_cfg.medium_confidence_threshold:
            band = "medium"
        else:
            band = "low"

        has_unverified_claims = any(check.status != "verified" for check in claim_checks)
        uncertain = band == "low" or has_unverified_claims or "i'm not sure" in current_answer.lower()
        if enable_web_crosscheck and uncertain and "i'm not sure" not in current_answer.lower():
            prefix = localized_uncertainty_prefix(lang_code)
            current_answer = f"{prefix}\n\n{current_answer}"

        summary = self._build_summary(score=score, band=band, checks=claim_checks, sources=sources, contradictions=contradictions)
        report = VerificationReport(
            confidence_score=round(score, 2),
            confidence_band=band,  # type: ignore[arg-type]
            verified_claims=claim_checks,
            contradictions_found=contradictions,
            self_critique_notes=critique_notes,
            revised=revised,
            uncertain=uncertain,
            sources=sources[:8],
            summary=summary,
        )
        return current_answer, report

    async def _judge_claims(
        self,
        claims: list[str],
        sources: list[SourceCitation],
        use_llm: bool = True,
    ) -> list[ClaimCheck]:
        if not sources:
            return [
                ClaimCheck(claim=c, status="unverified", evidence="No external source available to confirm.")
                for c in claims
            ]

        evidence_text = _format_sources_text(sources)

        if use_llm and self.brain is not None and self.brain.has_configured_provider():
            try:
                data = await self.brain.generate_json(
                    messages=[
                        {
                            "role": "user",
                            "content": f"Claims:\n{claims}\n\nRetrieved Evidence:\n{evidence_text}",
                        }
                    ],
                    system_prompt=(
                        "Evaluate each claim strictly against the retrieved evidence. "
                        "Classify each as 'verified', 'contradicted', or 'unverified'."
                    ),
                    schema_hint=(
                        '{"results": [{"claim": "...", "status": "verified|contradicted|unverified", '
                        '"evidence": "...", "source_url": "..."}]}'
                    ),
                    role="verifier",
                )
                parsed: list[ClaimCheck] = []
                for item in data.get("results", []):
                    st = str(item.get("status", "unverified")).lower()
                    if st not in ("verified", "contradicted", "unverified"):
                        st = "unverified"
                    parsed.append(
                        ClaimCheck(
                            claim=str(item.get("claim", "")),
                            status=st,  # type: ignore[arg-type]
                            evidence=str(item.get("evidence", "")),
                            source_url=str(item.get("source_url", "")),
                        )
                    )
                if parsed:
                    return parsed
            except Exception:
                pass

        # Deterministic overlap & numeric contradiction detector fallback
        return [self._heuristic_judge_claim(c, sources) for c in claims]

    @staticmethod
    def _heuristic_judge_claim(claim: str, sources: list[SourceCitation]) -> ClaimCheck:
        claim_words = {w for w in re.findall(r"[a-zA-Z0-9]{3,}", claim.lower())}
        claim_nums = set(re.findall(r"\b\d{2,}\b", claim))
        best_src: SourceCitation | None = None
        best_overlap = 0.0

        for src in sources:
            haystack = f"{src.title} {src.snippet}".lower()
            src_words = set(re.findall(r"[a-zA-Z0-9]{3,}", haystack))
            if not claim_words:
                continue
            overlap = len(claim_words & src_words) / len(claim_words)
            if overlap > best_overlap:
                best_overlap = overlap
                best_src = src

        if best_src is None or best_overlap < 0.25:
            return ClaimCheck(
                claim=claim,
                status="unverified",
                evidence="Insufficient supporting overlap in retrieved sources.",
            )

        src_text = f"{best_src.title} {best_src.snippet}"
        src_nums = set(re.findall(r"\b\d{2,}\b", src_text))
        # If claim cites specific numbers/years that differ sharply from numbers in a strongly matching source
        if claim_nums and src_nums and not (claim_nums & src_nums) and best_overlap >= 0.45:
            return ClaimCheck(
                claim=claim,
                status="contradicted",
                evidence=f"Numbers {sorted(claim_nums)} conflict with source values {sorted(src_nums)} in {best_src.title}.",
                source_url=best_src.url,
            )

        if best_overlap >= 0.45:
            return ClaimCheck(
                claim=claim,
                status="verified",
                evidence=best_src.snippet[:220],
                source_url=best_src.url,
            )

        return ClaimCheck(
            claim=claim,
            status="unverified",
            evidence=f"Partial overlap ({best_overlap:.0%}) with {best_src.title}.",
            source_url=best_src.url,
        )

    @staticmethod
    def _compute_confidence(
        claim_checks: list[ClaimCheck],
        sources: list[SourceCitation],
        tool_traces: list[ToolCallTrace],
        contradictions: list[str],
        draft_answer: str,
    ) -> float:
        # Direct deterministic tool verification (math_solver / python_sandbox / file_reader)
        deterministic_ok = any(
            t.success and t.tool_name in {"math_solver", "python_sandbox", "file_reader", "file_writer"}
            for t in tool_traces
        )
        if deterministic_ok and not claim_checks:
            return 0.94

        if not claim_checks:
            # Conversational or creative answer with no concrete factual assertions
            if "i'm not sure" in draft_answer.lower():
                return 0.40
            return 0.90 if sources else 0.88

        total = len(claim_checks)
        verified_n = sum(1 for c in claim_checks if c.status == "verified")
        contradicted_n = sum(1 for c in claim_checks if c.status == "contradicted")

        score = 0.45 + 0.45 * (verified_n / total) - 0.35 * (contradicted_n / total)
        if len({s.domain for s in sources if s.domain}) >= 2:
            score += 0.08
        if deterministic_ok:
            score += 0.05
        if contradictions and verified_n == 0:
            score = min(score, 0.35)
        if not sources and total > 0:
            score = min(score, 0.45)

        return max(0.05, min(0.99, score))

    @staticmethod
    def _build_summary(
        score: float,
        band: str,
        checks: list[ClaimCheck],
        sources: list[SourceCitation],
        contradictions: list[str],
    ) -> str:
        verified = sum(1 for c in checks if c.status == "verified")
        return (
            f"Reliability: {band.upper()} ({score:.0%}) | "
            f"Claims verified: {verified}/{len(checks)} | "
            f"Contradictions: {len(contradictions)} | Sources: {len(sources)}"
        )


def _format_sources_text(sources: list[SourceCitation]) -> str:
    if not sources:
        return ""
    return "\n".join(f"[{i}] {s.title} ({s.url}): {s.snippet}" for i, s in enumerate(sources, 1))
