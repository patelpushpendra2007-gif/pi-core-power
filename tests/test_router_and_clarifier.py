"""Tests for Intent Router (all 7 modules) and Ambiguity Clarifier."""

from __future__ import annotations

from pcp.core.clarifier import AmbiguityClarifier
from pcp.core.types import Attachment, Message, RouteIntent
from pcp.router.classifier import IntentRouter, temperature_for_query


async def test_router_classifies_all_seven_intents() -> None:
    router = IntentRouter()

    r_chat = await router.route("Hello! How are you today?")
    assert r_chat.primary_intent == RouteIntent.CHAT

    r_code = await router.route("Write a Python function to merge two sorted lists and debug traceback")
    assert r_code.primary_intent == RouteIntent.CODE

    r_math = await router.route("Solve equation 3*x**2 - 12 = 0")
    assert r_math.primary_intent == RouteIntent.MATH
    assert "math_solver" in r_math.recommended_tools

    r_research = await router.route("Who is the current Prime Minister of India and what is latest GDP news?")
    assert r_research.primary_intent == RouteIntent.RESEARCH
    assert r_research.needs_verification is True
    assert "web_search" in r_research.recommended_tools

    r_img = await router.route("Generate an image poster of a futuristic observatory at sunset")
    assert r_img.primary_intent == RouteIntent.IMAGE
    assert "image_generate" in r_img.recommended_tools

    r_file = await router.route("Read this PDF report and export summary to DOCX", attachments=[Attachment(path="a.pdf", kind="file")])
    assert r_file.primary_intent == RouteIntent.FILE

    r_auto = await router.route("Build a complete multi-step automation workflow to scrape prices and save Excel report")
    assert r_auto.primary_intent == RouteIntent.AUTOMATION
    assert r_auto.needs_multi_agent is True


async def test_general_advice_stays_on_chat_without_tools() -> None:
    decision = await IntentRouter().route("Is there a better approach?")

    assert decision.primary_intent == RouteIntent.CHAT
    assert decision.needs_verification is False
    assert decision.recommended_tools == []


async def test_file_formats_do_not_trigger_file_tools_without_upload() -> None:
    decision = await IntentRouter().route("What is a good way to organize my PDF notes?")

    assert decision.primary_intent == RouteIntent.CHAT
    assert "file_reader" not in decision.recommended_tools
    assert "file_writer" not in decision.recommended_tools


async def test_uploaded_file_reference_without_attachment_does_not_call_reader() -> None:
    decision = await IntentRouter().route("Please summarize the uploaded PDF.")

    assert decision.primary_intent == RouteIntent.FILE
    assert "file_reader" not in decision.recommended_tools


def test_query_temperature_matches_reasoning_and_creative_intents() -> None:
    assert temperature_for_query("Write a Python function", RouteIntent.CODE) == 0.3
    assert temperature_for_query("Solve this equation", RouteIntent.MATH) == 0.3
    assert temperature_for_query("Brainstorm ideas for a launch") == 0.65
    assert temperature_for_query("What do you recommend?") == 0.3


def test_emergency_detection_ignores_product_and_analytical_context() -> None:
    router = IntentRouter()

    assert not router.is_emergency_query(
        "Prepare a startup pitch deck for an SOS medical emergency and accident alert app."
    )
    assert not router.is_emergency_query(
        "Research software architecture for gas-leak and overdose detection."
    )
    assert router.is_emergency_query("My friend is unconscious and not breathing.")
    assert router.is_emergency_query(
        "I am in immediate danger right now; I cannot breathe."
    )


def test_clarifier_flags_ambiguous_prompts_only() -> None:
    clarifier = AmbiguityClarifier()

    amb1, q1 = clarifier.inspect("Summarize this PDF")
    assert amb1 is True and len(q1) >= 1

    amb2, q2 = clarifier.inspect("fix it")
    assert amb2 is True

    amb3, q3 = clarifier.inspect("convert 100")
    assert amb3 is True

    # With attachment, "Summarize this PDF" is NOT ambiguous
    amb_att, _ = clarifier.inspect("Summarize this PDF", attachments=[Attachment(path="doc.pdf", kind="file")])
    assert amb_att is False

    # With prior context, "fix it" is NOT flagged as completely empty
    amb_ctx, _ = clarifier.inspect("fix it", recent_history=[Message(role="user", content="Here is my Python script def add(a,b): return a-b with bug")])
    assert amb_ctx is False
