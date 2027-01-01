"""Private, continuous training of chat response preferences."""

import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from pcp.api.chat_learning import PATH
from pcp.api.server import create_app
from pcp.chat_learning import ChatLearner, blank, choices, signals, train
from pcp.core.types import RouteIntent
from pcp.tutor.storage import Collision, LocalStore
from tests.conftest import FakeLLMProvider

BASE = "https://studio.example"
HEADERS = {"X-PCP-Learning": "chat", "Origin": BASE}
QUESTION = "Explain rainbows in simple words with an example."
FOLLOW = "Explain why clouds look white."


def browser(app):
    return TestClient(app, base_url=BASE, headers=HEADERS)


def control(c, action="status", **data):
    return c.post(PATH, json={"action": action, **data})


def chat(c, text, *, stream=False, **extra):
    data = dict(message=text, multi_agent=False, verify=False, mode="balanced", learn_chat=True)
    result = c.post("/api/chat/stream" if stream else "/api/chat", json={**data, **extra})
    assert result.status_code == 200
    if stream:
        events = [json.loads(line[5:]) for line in result.text.splitlines() if line.startswith("data:")]
        return next(event["response"] for event in events if event["event"] == "complete")
    return result.json()


@pytest.fixture
def studio(orchestrator):
    provider = FakeLLMProvider("gemini")
    orchestrator.brain.register_provider("gemini", provider)
    return create_app(orchestrator), provider


@pytest.mark.parametrize("stream", [False, True])
def test_learn_cross_session_owner_isolation_and_pause(studio, stream):
    app, provider = studio
    a, b = browser(app), browser(app)
    assert control(a).json()["turns"] == 0
    initial = chat(a, QUESTION, stream=stream, session_id="one")["chat_learning"]
    assert initial["updated"] and initial["turns"] == 1
    assert initial["parameters"] > 0 and initial["applied"] == []
    assert initial["preferences"] == ["Simple language", "Examples"]
    private_cookie = next(c for c in a.cookies.jar if c.name.startswith("pcp_chat_preferences"))
    assert private_cookie.path == "/api/chat" and private_cookie.has_nonstandard_attr("HttpOnly")
    learned = chat(a, FOLLOW, stream=not stream, session_id="two")["chat_learning"]
    assert learned["turns"] == 2 and learned["applied"] == initial["preferences"]
    assert any("Include a small concrete example" in call["system_prompt"] for call in provider.calls)
    provider.calls.clear()
    assert chat(a, FOLLOW, session_id="three", learn_chat=False)["chat_learning"] is None
    assert control(a).json()["turns"] == 2
    assert chat(b, FOLLOW, session_id="two", user_id="default")["chat_learning"]["applied"] == []
    assert all("Optional presentation preferences" not in call["system_prompt"] for call in provider.calls)
    preferred = chat(a, FOLLOW, response_style="formal", session_id="four")["chat_learning"]
    assert not preferred["applied"] and preferred["turns"] == 3


def test_feedback_pair_reset_leave(studio):
    app, _ = studio
    a, b = browser(app), browser(app)
    state = chat(a, QUESTION)["chat_learning"]
    code = control(a, "code").json()["code"]
    assert len(code) == 32 and code not in str(state)
    assert control(b, "join", code=code).json()["turns"] == 1
    result = control(b, "feedback", label="short", revision=state["revision"]).json()
    assert result["feedback"] == 1 and "Concise" in result["preferences"]
    assert control(a, "reset", revision=state["revision"]).status_code == 409
    assert "Concise" in chat(a, FOLLOW)["chat_learning"]["applied"]
    reset = control(a, "reset", revision=control(b).json()["revision"]).json()
    assert not reset["parameters"] and not reset["turns"]
    assert control(b).json() == reset
    assert control(b, "leave").status_code == 200 and control(b, "code").status_code == 400
    assert control(b).json()["revision"] == 0


def test_no_training_on_provider_failure_or_practice(studio):
    app, provider = studio
    c = browser(app)
    assert chat(c, "/web-basics ask CSS Grid or flexbox for layout?")["chat_learning"] is None
    provider.should_fail = True
    reply = chat(c, QUESTION)
    assert reply["chat_learning"] is None
    assert control(c).json()["turns"] == 0


def test_storage_outage_does_not_block_reply(studio):
    app, _ = studio
    c = browser(app)
    for method in ("read", "write"):
        with patch.object(app.state.chat_store, method, AsyncMock(side_effect=OSError("unavailable"))):
            result = chat(c, QUESTION)
            assert result["answer"] == "Deterministic test response."
            assert result["chat_learning"]["updated"] is False
    assert control(c).json()["turns"] == 0


def test_control_access(studio, orchestrator, monkeypatch):
    app, _ = studio
    a = browser(app)
    assert a.post(PATH, json={"action": "status"}, headers={"origin": "https://other.test"}).status_code == 403
    assert TestClient(app, base_url=BASE).post(PATH, json={"action": "status"}).status_code == 403
    assert control(a, "join", code="bad").status_code == 400
    assert control(a, "feedback", label="user supplied text", revision=0).status_code == 422
    assert control(a, "reset", weights={}).status_code == 422
    monkeypatch.setenv("PCP_GUEST_CHAT", "off")
    assert control(browser(create_app(orchestrator))).status_code == 403


async def test_concurrent_turns_and_reset_fence(tmp_path):
    store = LocalStore(tmp_path / "chat.sqlite3")
    a, b = ChatLearner(store, "demo"), ChatLearner(store, "demo")
    for model in (a, b):
        assert not await model.guide(QUESTION, RouteIntent.CHAT, "en", "normal")
    assert (await a.commit())["turns"] == 1
    assert (await b.commit())["turns"] == 2
    saved = (await store.read("demo"))[1]
    assert "rainbow" not in json.dumps(saved).lower()
    assert "Deterministic" not in json.dumps(saved)
    await b.commit("reset", expected=2)
    with pytest.raises(Collision):
        await a.commit()
    assert (await store.read("demo"))[1] == blank(1)


def test_weights_are_learned_and_used():
    model = blank()
    inputs, labels = signals("Simple words mein example do, short me", RouteIntent.CHAT, "hinglish", "normal")
    train(model, inputs, labels)
    assert choices(model, inputs) == {"length": "short", "level": "simple", "example": "example"}
    before = model["weights"]["length"]["all"]["short"]
    train(model, inputs, {"length": "detailed"}, feedback=True)
    assert model["weights"]["length"]["all"]["short"] < before
    assert choices(model, inputs)["length"] == "detailed"


async def test_language_adaptation_only_for_ambiguous_followups(tmp_path):
    store = LocalStore(tmp_path / "language.sqlite3")
    for _ in range(3):
        model = ChatLearner(store, "demo")
        await model.guide("Mujhe baarish kaise hoti hai samjhao", RouteIntent.CHAT, "hinglish", "normal")
        result = await model.finish()
    assert result["followup_language"] == "Hinglish"
    for text, allow, expected in [("continue", True, "hinglish"), ("continue", False, None),
                                  ("Please answer in English", True, None)]:
        model = ChatLearner(store, "demo")
        await model.guide(text, RouteIntent.CHAT, "en", "normal", allow_language=allow)
        assert model.language == expected
        if text == "continue":
            assert "language" not in model.targets
