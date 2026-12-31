"""Exercise the packaged weights, chat boundary and reproducible evaluation."""

import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from pcp.api.server import create_app
from pcp.tutor.model import MODEL_NAME, classify, lesson_for, load_tutor
from scripts.train_web_tutor import DATA, evaluate, read_split
from tests.conftest import FakeLLMProvider


def test_saved_topic_model_and_report():
    model, lessons = load_tutor()
    report = json.loads((DATA / "report.json").read_text(encoding="utf-8"))
    seen = set()
    train = read_split("train", seen)
    validation = read_split("validation", seen)
    test = read_split("test", seen)
    assert len(train) == report["training_questions"]
    assert len(model["weights"]) == report["features"]
    assert report["model"] == model["version"] == MODEL_NAME
    assert len(lessons) == report["topics"] and "other" not in lessons
    for lesson in lessons.values():
        for lang in ("en", "hinglish"):
            assert len(lesson[lang]) == 2 and all(lesson[lang])
    assert evaluate(model, validation) == report["validation"]
    assert evaluate(model, test) == report["test"]
    assert report["test"]["overall_accuracy"] >= 0.85
    assert report["test"]["wrong_lesson"] <= 6


@pytest.mark.parametrize("question,topic", [
    ("Flexbox aur Grid mein farak kya hai?", "flex_grid"),
    ("What is a JS promise?", "promise"),
    ("Image ka alt text kyun zaroori hai?", "alt"),
    ("How are let and const different?", "variables"),
    ("Which is better for a search form GET or POST?", "get_post"),
    ("Tell me about cricket", "other"),
    ("xyzzz", "other"),
])
def test_recognizes_concepts_and_abstains(question, topic):
    model, _ = load_tutor()
    assert classify(model, question) == topic


@pytest.mark.parametrize("question", [
    "CSS grid width 900px", "form value 'coffee'", 'Form field "tea"', "“My city” JS length",
    "https://example.org/dom", "JSON [1,2,3]", "How to use <button>", "x" * 501,
])
def test_does_not_replace_calculations_or_accept_markups(question):
    assert lesson_for(question, "en") is None


def test_guest_lessons_and_stream_use_trained_model(orchestrator):
    fake = FakeLLMProvider("gemini")
    orchestrator.brain.register_provider("gemini", fake)
    visitor = TestClient(create_app(orchestrator), base_url="https://studio.example")
    with patch("pcp.custom_practice._run") as worker:
        payload = {"message": "/web-basics ask Flexbox aur Grid mein farak kya hai?"}
        initial = visitor.post("/api/chat", json=payload).json()
        assert initial["model_used"] == MODEL_NAME and "Misaal" in initial["answer"]
        assert not initial.get("practice_example") and "Server Python" not in initial["answer"]
        payload.update(message="/web-basics ask What is a JS promise?", preferred_language="en")
        stream = visitor.post("/api/chat/stream", json=payload)
        events = [json.loads(line[5:]) for line in stream.text.splitlines() if line.startswith("data:")]
        reply = next(e["response"] for e in events if e["event"] == "complete")
        assert "Promises and await" in reply["answer"] and "Example" in reply["answer"]
        assert reply["model_used"] == MODEL_NAME and not reply.get("practice_example")
        unknown = visitor.post("/api/chat", json={"message": "/web-basics ask Tell me about cricket"}).json()
        assert not unknown["model_used"] and not unknown.get("practice_example")
        orchestrator.skills.set_enabled("web-basics", False)
        disabled = visitor.post("/api/chat", json=payload).json()
        assert "not enabled" in disabled["answer"] and not disabled["model_used"]
        worker.assert_not_called()
    assert not fake.calls


@pytest.mark.parametrize("sample", ["'apple pie'", "“apple pie”"])
async def test_existing_text_checks_still_run(orchestrator, sample):
    reply = await orchestrator.handle_message("/web-basics ask GET form q value " + sample)
    assert reply.practice_example.result == "q=apple+pie"
    assert reply.model_used != MODEL_NAME


def test_missing_model_does_not_guess():
    with patch("pcp.tutor.model.load_tutor", side_effect=FileNotFoundError):
        assert lesson_for("Grid vs Flexbox", "en") is None
