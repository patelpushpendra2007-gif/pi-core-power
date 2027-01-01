"""Online topic selection stays scoped to the browser and to concept questions."""

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from pcp.api.server import create_app
from pcp.core.types import TutorHint
from pcp.tutor.model import load_tutor, match_lesson

QUESTION = "CSS Grid or flexbox for mosaic tiles?"
PROMPT = "/web-basics ask "
TOPIC = "flex_grid"


def test_automatic_labels_require_independent_support():
    _, signal = match_lesson(QUESTION, "en")
    assert signal["topic"] == TOPIC and signal["can_learn"] and not signal["personal"]
    assert signal["titles"][TOPIC] == "Flexbox vs Grid"
    _, short = match_lesson("Flexbox", "en")
    assert not short["can_learn"]
    _, unknown = match_lesson("Mosaic tiles", "en")
    assert unknown["topic"] == "other" and not unknown["can_learn"]
    _, learned = match_lesson(QUESTION, "en", TutorHint(topic=TOPIC))
    assert learned["personal"] and not learned["can_learn"]


def test_hint_is_only_a_topic_and_never_changes_the_shared_model():
    model, _ = load_tutor()
    before = json.dumps(model)
    auto = TutorHint(topic="alt")
    correction = TutorHint(topic="alt", confirmed=True)
    assert match_lesson(QUESTION, "en", auto)[1]["topic"] == TOPIC
    assert match_lesson(QUESTION, "en", correction)[1]["topic"] == "alt"
    assert match_lesson(QUESTION, "en", TutorHint(topic="missing", confirmed=True))[1]["topic"] == TOPIC
    assert match_lesson(QUESTION, "en", TutorHint(topic="other", confirmed=True))[0] is None
    assert match_lesson(QUESTION, "en")[1]["topic"] == TOPIC
    assert json.dumps(model) == before


def test_guest_stream_only_uses_hint_on_this_request(orchestrator):
    client = TestClient(create_app(orchestrator), base_url="https://studio.example")
    question = {"message": PROMPT + "Mosaic tiles", "preferred_language": "en"}
    with patch("pcp.custom_practice._run") as worker:
        hint = {"topic": TOPIC, "confirmed": False}
        reply = client.post("/api/chat/stream", json={**question, "tutor_hint": hint})
        events = [json.loads(line[5:]) for line in reply.text.splitlines() if line.startswith("data:")]
        result = next(e["response"] for e in events if e["event"] == "complete")
        assert result["tutor_feedback"]["personal"] and "Flexbox vs Grid" in result["answer"]
        assert not result["tutor_feedback"]["can_learn"]
        without = client.post("/api/chat", json=question).json()
        assert without["tutor_feedback"]["topic"] == "other"
        assert not without["model_used"]
        worker.assert_not_called()


def test_hint_does_not_change_calculations_or_access(orchestrator):
    client = TestClient(create_app(orchestrator), base_url="https://studio.example")
    payload = {"message": PROMPT + "20% of a 500px parent?", "tutor_hint": {"topic": TOPIC, "confirmed": True}}
    result = client.post("/api/chat", json=payload).json()
    assert result["practice_example"]["result"] == "100px" and not result.get("tutor_feedback")
    for hint in ({"topic": "a" * 33}, {"topic": TOPIC, "confirmed": "yes"}):
        assert client.post("/api/chat", json={**payload, "tutor_hint": hint}).status_code == 422
    payload["message"] = PROMPT + "https://example.org"
    assert not client.post("/api/chat", json=payload).json().get("tutor_feedback")
    orchestrator.skills.set_enabled("web-basics", False)
    payload["message"] = PROMPT + QUESTION
    assert "not enabled" in client.post("/api/chat", json=payload).json()["answer"]


@pytest.mark.skipif(os.getenv("PCP_TEST_CHROMIUM") != "1", reason="Requires local Playwright Chromium")
def test_browser_learning_lifecycle():
    from playwright.sync_api import sync_playwright

    web = Path(__file__).resolve().parents[1] / "web"
    html = (web / "index.html").read_text(encoding="utf-8").split("<script")[0]
    html += '<div class="test"><div class="meta-bar"></div></div>'
    _, meta = match_lesson(QUESTION, "en")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(chromium_sandbox=True)
        page = browser.new_page()
        page.route("**/*", lambda route: route.fulfill(body=html, content_type="text/html")
                   if route.request.resource_type == "document" else route.abort())

        def open_app():
            page.goto("https://studio.example/")
            page.add_script_tag(content="const state = {auth: {owner:false}}")
            page.add_script_tag(path=web / "tutor-learning.js")
            page.evaluate("tutorLearning.bind()")

        def predict(q="Mosaic tiles"):
            return page.evaluate("msg => tutorLearning.predict(msg)", PROMPT + q)

        def teach():
            page.evaluate("""args => tutorLearning.attach(document.querySelector('.test'), args[0],
                          {tutor_feedback: args[1], language:{code:'en'}})""", [PROMPT + QUESTION, meta])

        open_app()
        assert predict() is None
        teach()
        assert predict() == {"topic": TOPIC, "confirmed": False}
        assert "4 weights" in page.locator("#learningModel").text_content()
        prepared = page.evaluate("msg => tutorLearning.prepare(msg)", PROMPT + "Mosaic tiles")
        assert prepared["tutor_hint"]["source"] == "weights"
        assert prepared["tutor_hint"]["topic"] == TOPIC
        assert predict("Mosaic tiles 300px") is None
        assert predict("Something unrelated") is None
        assert page.evaluate("tutorLearning.predict('Mosaic tiles')") is None
        saved = page.evaluate("localStorage.getItem('pcp-web-tutor-learning-v1-guest')")
        assert "mosaic" not in saved and "tiles" not in saved
        open_app()
        assert predict()["topic"] == TOPIC
        page.evaluate("state.auth.owner = true")
        assert predict() is None
        page.evaluate("state.auth.owner = false")
        teach()
        assert page.locator("#learningSummary").text_content().startswith("1 ")
        page.locator(".test select").select_option("image_fit")
        page.locator(".test button").click()
        assert predict() == {"topic": "image_fit", "confirmed": True}
        page.evaluate("document.querySelector('#learningUndo').click()")
        assert predict() == {"topic": TOPIC, "confirmed": False}
        page.evaluate("document.querySelector('#learningToggle').click()")
        open_app()
        assert predict() is None
        teach()
        assert not page.locator(".test select").count()
        page.evaluate("document.querySelector('#learningToggle').click()")
        assert predict()["topic"] == TOPIC
        page.once("dialog", lambda dialog: dialog.accept())
        page.evaluate("document.querySelector('#learningClear').click()")
        open_app()
        assert predict() is None and page.locator("#learningUndo").is_disabled()
        # Equal similarity to different topics must not teach an ambiguous match.
        teach()
        page.evaluate("""meta => tutorLearning.attach(document.querySelector('.test'),
                      '/web-basics ask Cover contain mosaic tiles', {tutor_feedback:meta})""",
                      {**meta, "topic": "image_fit"})
        assert predict() is None
        assert predict(QUESTION)["topic"] == TOPIC
        page.evaluate("""meta => {
            for (let i=0; i<70; i++) {
                const suffix = 'sample' + String.fromCharCode(97 + i % 26, 97 + Math.floor(i / 26));
                tutorLearning.attach(document.querySelector('.test'), '/web-basics ask Grid flexbox ' + suffix,
                                    {tutor_feedback:meta});
            }
        }""", meta)
        assert page.locator("#learningSummary").text_content().startswith("72 ")
        assert predict(QUESTION)["topic"] == TOPIC
        assert predict() is None
        page.evaluate("localStorage.setItem('pcp-web-tutor-learning-v1-guest', 'broken')")
        assert predict() is None
        browser.close()
