"""Check learner-provided web examples using data-only jobs."""

import asyncio
import json
import os
import subprocess
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from pcp.api.server import create_app
from pcp.custom_practice import interpret, solve_example
from pcp.practice_worker import example_results
from pcp.web_practice import PracticeError
from tests.conftest import FakeLLMProvider


EXAMPLES = [
    ("1180px ka grid, 4 equal columns aur 20px ka gap. Ek ki width?", "grid", "280px"),
    ("1000px container mein 4 columns, gap 20px", "grid", "235px"),
    ("CSS grid width 770px with 3 columns and no gaps", "grid", "256.67px"),
    ("Width 321px, padding 10px, border 3px. How wide?", "box", "347px"),
    ("Child is 36% of a 750px parent. Width?", "percent", "270px"),
    ("27.5vw at a viewport of 1440 pixels", "vw", "396px"),
    ("font size 1.125rem at root 16px?", "rem", "18px"),
    ("Parent 20px, child font size .75em?", "em", "15px"),
    ("What is the height at 320px wide for a 1920×1080 image?", "resize", "180px"),
    ("Convert #f04 to RGB", "hex", "rgb(255, 0, 68)"),
    ("RGB(12, 222, 164) ka HEX?", "rgb", "#0CDEA4"),
    ("What does HTTP 204 mean for Response.ok?", "http", "true"),
    ("HTTP 503 mein Response.ok?", "http", "false"),
    ('UTF-8 bytes in "Pi 😊"?', "utf8", "7"),
    ('JS length of "प😊"?', "length", "3"),
    ('Form value "A + B *~"', "form", "q=A+%2B+B+*%7E"),
    ('How many items in JSON [3, [4, 5], {}]?', "json", "3"),
    ('Count JSON keys in {"name":"Pi","menu":[1,2]}', "json", "2"),
    ('GET If-None-Match "beta" and ETag "beta"', "cache", "304"),
    ('GET If-None-Match "v2" and ETag "v3"', "cache", "200"),
]


@pytest.mark.parametrize("question,expected_kind,expected", EXAMPLES)
async def test_own_values_without_model(question, expected_kind, expected):
    brain = Mock()
    brain.has_active_provider.return_value = False
    kind, values = await interpret(question, brain, "hinglish")
    assert kind == expected_kind
    assert example_results({"kind": kind, "values": values})[0][0] == expected
    brain.generate_json.assert_not_called()


@pytest.mark.parametrize("question", [
    "", "A" * 501, 'UTF-8 bytes in "' + "a" * 121 + '"', 'length "<b>text</b>"',
    "HTTP 204 https://example.org", "HTTP 800", "CSS grid 80px 3 columns 44px gap",
    "CSS grid 350px with 2.5 columns", "grid 200px 65 columns", "width: -3px padding 5px",
    "RGB(333, 22, 13) to HEX", "count JSON [3,]", "JSON size [NaN]", "grid 20px gap",
    "shell command", "CSS 1rem", "100px viewport 999vw", "JS length password 'test'",
])
async def test_unsupported_questions_skip_the_worker(question):
    brain = Mock()
    brain.has_active_provider.return_value = False
    with patch("pcp.custom_practice._run") as run, pytest.raises(PracticeError):
        await solve_example(question, brain, "en")
    run.assert_not_called()


async def test_only_valid_model_operands_reach_python(orchestrator):
    question = "CSS layout spans 840 pixels, split into 4 identical tracks separated by 16 pixels."
    answer = {"kind": "grid", "values": [840, 4.0, 16]}
    provider = FakeLLMProvider("gemini", json_responder=lambda *_: answer)
    orchestrator.brain.register_provider("gemini", provider)
    with patch("pcp.custom_practice._run", return_value=[["198px", "grid"]]) as run:
        _, exercise = await solve_example(question, orchestrator.brain, "en")
        assert exercise["result"] == "198px"
        run.assert_called_once_with("example", {"kind": "grid", "values": [840, 4, 16]})
        assert provider.calls[0]["messages"] == [{"role": "user", "content": question}]
        for kind, values in [
            ("other", [840, 4, 16]), ("grid", [840, 4, 10]), ("grid", [840, 4, "16"]),
            ("grid", [840, True, 16]), ("grid", [840, 4, 0]), ("grid", [840, 4]),
            ("grid", [840, 4, [16]]), ("grid", None), ("json", [840, 4, 16]),
        ]:
            answer.update(kind=kind, values=values)
            with pytest.raises(PracticeError):
                await solve_example(question, orchestrator.brain, "en")
        assert run.call_count == 1


def test_guest_submit_and_direct_chat(orchestrator, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("DUMMY_PROVIDER_KEY", "test-value")
    visitor = TestClient(create_app(orchestrator), base_url="https://studio.example")
    request = {"message": "/web-basics ask 40% of a 980px parent?", "preferred_language": "en"}
    with patch("pcp.web_practice.subprocess.run", wraps=subprocess.run) as run:
        report = visitor.post("/api/chat", json=request).json()
        assert run.call_count == 1
        args, kwargs = run.call_args
        assert args[0][1:3] == ["-I", "-S"] and args[0][-1] == "example"
        assert not kwargs["shell"] and "DUMMY_PROVIDER_KEY" not in kwargs["env"]
        assert json.loads(kwargs["input"]) == {"kind": "percent", "values": [980, 40]}
    assert report["provider_used"] == "web-practice"
    assert report["practice_example"] == {"kind": "percent", "values": [980, 40], "result": "392px"}
    assert "980 x 40 / 100" in report["answer"] and "Both checks agree" not in report["answer"]
    stream = visitor.post("/api/chat/stream", json={"message": '/web-basics ask "Pi 😊" UTF-8 bytes?'})
    events = [json.loads(line[5:]) for line in stream.text.splitlines() if line.startswith("data:")]
    reply = next(e["response"] for e in events if e["event"] == "complete")
    assert reply["practice_example"]["result"] == "7"
    assert "7 UTF-8 bytes" in reply["answer"]


def test_guest_chat_controls_and_disabled_skill(orchestrator, monkeypatch):
    visitor = TestClient(create_app(orchestrator), base_url="https://studio.example")
    payload = {"message": "/web-basics ask HTTP 200 Response.ok?"}
    with patch("pcp.custom_practice._run") as run:
        orchestrator.skills.set_enabled("web-basics", False)
        assert "not enabled" in visitor.post("/api/chat", json=payload).json()["answer"]
        orchestrator.skills.set_enabled("web-basics", True)
        monkeypatch.setenv("PCP_GUEST_CHAT", "off")
        visitor = TestClient(create_app(orchestrator), base_url="https://studio.example")
        assert visitor.post("/api/chat", json=payload).status_code == 403
        run.assert_not_called()


@pytest.mark.skipif(os.getenv("PCP_TEST_CHROMIUM") != "1", reason="Requires local Playwright Chromium")
def test_browser_checks_real_layout_and_reports_disagreement():
    from playwright.sync_api import sync_playwright

    script = Path(__file__).resolve().parents[1] / "web/custom-practice.js"
    brain = Mock()
    brain.has_active_provider.return_value = False
    tasks = []
    for question, kind, expected in EXAMPLES:
        _, values = asyncio.run(interpret(question, brain, "en"))
        tasks.append({"kind": kind, "values": values, "result": expected})
    with sync_playwright() as pw:
        browser = pw.chromium.launch(chromium_sandbox=True)
        page = browser.new_page(offline=True)
        page.add_script_tag(path=script)
        response = {"answer": "Title\n\nCalculation", "language": {"code": "en"}}
        for task in tasks:
            response["practice_example"] = task
            assert "Both checks agree" in page.evaluate("verifyPracticeExample", response), task
        response["practice_example"] = tasks[0]
        response["practice_example"]["result"] = "200px"
        assert "checks disagree" in page.evaluate("verifyPracticeExample", response)
        assert page.locator("iframe").count() == 0
        browser.close()
