"""The local browser and hosted browser both check the same ten built-in examples."""

import json
import os
import subprocess
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from pcp import web_practice as practice
from pcp.api.server import create_app
from pcp.cli.app import app
from pcp.practice_worker import python_results
from tests.conftest import owner_client

BANK = json.loads(practice._BANK.read_text(encoding="utf-8"))
SAMPLES = [item["sample"] for item in BANK]
CHOICES = "".join("ABC"[q["correct"]] for q in BANK)


def test_python_checks_compute_values():
    results = python_results(SAMPLES)
    assert [value for value, _ in results] == [q["options"][q["correct"]] for q in BANK]
    other = list(SAMPLES)
    other[0] = "https://learn.example/notes?page=2#about"
    assert python_results(other)[0][0] == "/notes?page=2"


def test_cli_solves_without_answer_key(tmp_path, monkeypatch):
    questions = [{k: v for k, v in q.items() if k != "correct"} for q in BANK]
    questions[2]["options"] = list(reversed(questions[2]["options"]))
    path = tmp_path / "quiz.json"
    path.write_text(json.dumps(questions), encoding="utf-8")
    monkeypatch.setattr(practice, "_BANK", path)
    jobs = []

    def worker(job, samples):
        jobs.append(job)
        assert samples == SAMPLES
        return python_results(samples)

    monkeypatch.setattr(practice, "_run", worker)
    result = CliRunner().invoke(app, ["web-practice", "--solve", "3", "--lang", "en"])
    assert result.exit_code == 0, result.output
    assert jobs == ["python", "chromium"]
    assert "C /books?q=Web+Basics" in " ".join(result.output.split())
    assert "URL fragments" not in result.output


def test_disagreement_does_not_show_verified_answer(monkeypatch):
    def worker(job, samples):
        rows = python_results(samples)
        if job == "chromium":
            rows[1][0] = "/other"
        return rows

    monkeypatch.setattr(practice, "_run", worker)
    with pytest.raises(practice.PracticeError, match="Question 2"):
        practice.demonstrate("all", "hinglish")


def test_timeout_reports_no_verification(monkeypatch):
    monkeypatch.setenv("DUMMY_PROVIDER_KEY", "test-value")
    with patch("pcp.web_practice.subprocess.run", side_effect=subprocess.TimeoutExpired("job", 6)) as run:
        with pytest.raises(practice.PracticeError, match="timed out"):
            practice.demonstrate("1", "en")
        assert run.call_args.kwargs["shell"] is False
        assert "DUMMY_PROVIDER_KEY" not in run.call_args.kwargs["env"]
        assert json.loads(run.call_args.kwargs["input"]) == SAMPLES


def test_practice_chat_respects_access_and_selection(orchestrator):
    api = create_app(orchestrator)
    local = owner_client(api)
    visitor = TestClient(api, base_url="https://studio.example", client=("192.0.2.10", 8000))
    assert local.get("/api/auth/status").json()["local_practice"]
    status = visitor.get("/api/auth/status").json()
    assert status["practice_enabled"] and not status["local_practice"]
    with patch("pcp.web_practice._run") as run:
        for selection in ("0", "11", "3 extra", "https://example.org/"):
            r = local.post("/api/chat", json={"message": "/web-basics solve " + selection})
            assert r.json()["answer"] == practice.USAGE
        blocked = visitor.post("/api/chat", json={"message": "/web-basics solve all"})
        assert "Open Web Practice" in blocked.json()["answer"]
        orchestrator.skills.set_enabled("web-basics", False)
        disabled = local.post("/api/chat", json={"message": "/web-basics solve 1"})
        assert "not enabled" in disabled.json()["answer"]
        run.assert_not_called()


def test_hosted_owner_needs_browser_choices(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    with patch("pcp.web_practice._run") as run:
        with pytest.raises(practice.PracticeError, match="Open Web Practice"):
            practice.demonstrate("all", "en")
        run.assert_not_called()


def test_hosted_checks_use_only_the_fixed_python_program(orchestrator, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    client = TestClient(create_app(orchestrator), base_url="https://studio.example")
    payload = {"message": "/web-basics solve all", "practice_choices": CHOICES}
    with patch("pcp.web_practice._run", wraps=practice._run) as run:
        report = client.post("/api/chat", json=payload).json()
        run.assert_called_once_with("python", SAMPLES)
    assert report["provider_used"] == "web-practice"
    assert "**10 / 10**" in report["answer"]
    assert report["answer"].count("**Browser**") == report["answer"].count("**Python terminal**") == 10
    assert "Chromium" not in report["answer"]
    payload.update(message="/web-basics solve 3", preferred_language="en")
    stream = client.post("/api/chat/stream", json=payload)
    events = [json.loads(line[5:]) for line in stream.text.splitlines() if line.startswith("data:")]
    answer = next(e["response"]["answer"] for e in events if e["event"] == "complete")
    assert "GET forms" in answer and "/books?q=Web+Basics" in answer
    assert "URL fragments" not in answer and "Browser and Python agree" in answer


def test_hosted_checks_reject_invalid_or_disagreeing_answers(orchestrator):
    client = TestClient(create_app(orchestrator), base_url="https://studio.example")
    payload = {"message": "/web-basics solve 1"}
    with patch("pcp.web_practice._run") as run:
        for invalid in ("x" * 10, "AA", "A" * 11, ["A"] * 10):
            assert client.post("/api/chat", json={**payload, "practice_choices": invalid}).status_code == 422
        run.assert_not_called()
    wrong = ("A" if CHOICES[0] != "A" else "B") + CHOICES[1:]
    r = client.post("/api/chat", json={**payload, "practice_choices": wrong})
    assert "could not be verified" in r.json()["answer"]


def test_hosted_visitor_controls_follow_guest_chat(orchestrator, monkeypatch):
    monkeypatch.setenv("PCP_GUEST_CHAT", "off")
    client = TestClient(create_app(orchestrator), base_url="https://studio.example")
    assert not client.get("/api/auth/status").json()["practice_enabled"]
    with patch("pcp.web_practice._run") as run:
        r = client.post("/api/chat", json={"message": "/web-basics solve 1", "practice_choices": CHOICES})
        assert r.status_code == 403
        run.assert_not_called()


@pytest.mark.skipif(os.getenv("PCP_TEST_CHROMIUM") != "1", reason="Requires local Playwright Chromium")
def test_real_local_demo(orchestrator):
    response = owner_client(create_app(orchestrator)).post("/api/chat", json={"message": "/web-basics solve all"})
    result = response.json()
    assert result["provider_used"] == "local-practice"
    assert result["skills_used"] == ["web-basics"]
    assert "10 / 10" in result["answer"]
    for item in BANK:
        assert item["topic"] in result["answer"]
        assert item["hinglish"]["why"] in result["answer"]
        assert item["options"][item["correct"]] in result["answer"]
