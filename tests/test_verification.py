"""Tests for Verification Engine: Self-Critique, Hallucination Detection, and Epistemic Honesty."""

from __future__ import annotations

from pcp.brain.manager import BrainManager
from pcp.core.types import SourceCitation
from pcp.tools.base import BaseTool, ToolResult
from pcp.tools.registry import build_default_registry
from pcp.verification.engine import VerificationEngine
from tests.conftest import FakeLLMProvider


class _MockWebSearchTool(BaseTool):
    name = "web_search"
    category = "web"
    description = "Mock web search for deterministic verification tests"

    def __init__(self, sources: list[SourceCitation]) -> None:
        self._sources = sources

    async def execute(self, **kwargs) -> ToolResult:
        return ToolResult(success=True, text="mock search", sources=self._sources)


def test_chat_without_factual_claims_gets_high_confidence() -> None:
    score = VerificationEngine._compute_confidence(
        claim_checks=[],
        sources=[],
        tool_traces=[],
        contradictions=[],
        draft_answer="A concise conversational response.",
    )

    assert 0.85 <= score <= 0.96


async def test_self_critique_fixes_arithmetic_error(isolated_config) -> None:
    brain = BrainManager(isolated_config)
    registry = build_default_registry(isolated_config, brain)
    verifier = VerificationEngine(isolated_config, brain=None, tools=registry)

    final_ans, report = await verifier.verify(
        user_query="What is 25 * 4?",
        draft_answer="The product is 25 * 4 = 90.",
        enable_web_crosscheck=False,
    )
    assert "25 * 4 = 100" in final_ans
    assert report.revised is True
    assert any("arithmetic" in n.lower() for n in report.self_critique_notes)


async def test_hallucination_detector_catches_contradiction_and_revises(isolated_config) -> None:
    brain = BrainManager(isolated_config)

    def json_resp(messages, system_prompt):
        sp = system_prompt.lower()
        if "extract up to 4" in sp:
            return {"claims": ["Python was first released in 1998."]}
        if "evaluate each claim" in sp:
            return {
                "results": [
                    {
                        "claim": "Python was first released in 1998.",
                        "status": "contradicted",
                        "evidence": "Python was first released in 1991 by Guido van Rossum.",
                        "source_url": "https://docs.python.org/history",
                    }
                ]
            }
        return {"has_issues": False, "issues": []}

    brain.register_provider(
        "gemini",
        FakeLLMProvider(
            "gemini",
            configured=True,
            text_responder=lambda _m, _s: "Python was first released in 1991 by Guido van Rossum [1].",
            json_responder=json_resp,
        ),
    )

    registry = build_default_registry(isolated_config, brain)
    registry.register(
        _MockWebSearchTool(
            [
                SourceCitation(
                    title="Python History",
                    url="https://docs.python.org/history",
                    snippet="Python was created by Guido van Rossum and first released in 1991.",
                    domain="docs.python.org",
                )
            ]
        )
    )
    verifier = VerificationEngine(isolated_config, brain=brain, tools=registry)

    final_ans, report = await verifier.verify(
        user_query="When was Python first released?",
        draft_answer="Python was first released in 1998.",
        enable_web_crosscheck=True,
    )
    assert "1991" in final_ans
    assert report.revised is True
    assert len(report.contradictions_found) == 1
    assert report.confidence_band == "low"
    assert report.uncertain is True


async def test_low_confidence_unverified_claim_enforces_im_not_sure(isolated_config) -> None:
    brain = BrainManager(isolated_config)
    registry = build_default_registry(isolated_config, brain)
    registry.register(_MockWebSearchTool([]))
    verifier = VerificationEngine(isolated_config, brain=None, tools=registry)

    final_ans, report = await verifier.verify(
        user_query="What was Zorgon Corp revenue in 2029?",
        draft_answer="Zorgon Corp generated 500 million dollars in 2029.",
        enable_web_crosscheck=True,
    )
    assert "i'm not sure" in final_ans.lower()
    assert report.confidence_band == "low"
    assert report.uncertain is True


async def test_low_confidence_without_web_crosscheck_does_not_add_uncertainty_prefix(isolated_config) -> None:
    brain = BrainManager(isolated_config)
    registry = build_default_registry(isolated_config, brain)
    verifier = VerificationEngine(isolated_config, brain=None, tools=registry)

    final_ans, report = await verifier.verify(
        user_query="What was Zorgon Corp revenue in 2029?",
        draft_answer="Zorgon Corp generated 500 million dollars in 2029.",
        enable_web_crosscheck=False,
    )

    assert final_ans.startswith("Zorgon Corp generated")
    assert "i'm not sure" not in final_ans.lower()
    assert report.confidence_band == "low"
    assert report.uncertain is True


async def test_high_confidence_verified_claim(isolated_config) -> None:
    brain = BrainManager(isolated_config)
    registry = build_default_registry(isolated_config, brain)
    registry.register(
        _MockWebSearchTool(
            [
                SourceCitation(
                    title="ISRO Chandrayaan-3",
                    url="https://www.isro.gov.in/chandrayaan3",
                    snippet="Chandrayaan-3 successfully landed near the lunar south pole in August 2023.",
                    domain="isro.gov.in",
                ),
                SourceCitation(
                    title="Wikipedia Chandrayaan-3",
                    url="https://en.wikipedia.org/wiki/Chandrayaan-3",
                    snippet="Chandrayaan-3 landed on the Moon in August 2023.",
                    domain="en.wikipedia.org",
                ),
            ]
        )
    )
    verifier = VerificationEngine(isolated_config, brain=None, tools=registry)
    final_ans, report = await verifier.verify(
        user_query="When did Chandrayaan-3 land on the Moon?",
        draft_answer="Chandrayaan-3 successfully landed on the Moon in August 2023.",
        enable_web_crosscheck=True,
    )
    assert report.confidence_band == "high"
    assert report.confidence_score >= 0.80
    assert len(report.sources) >= 2
