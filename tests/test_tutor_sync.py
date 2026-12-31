"""Learning on new web topics and opt-in sharing across independent browsers."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from pcp.api.server import create_app
from pcp.api.tutor_sync import PATH
from pcp.tutor.discovery import LearnedLesson, discover, eligible
from pcp.tutor.storage import Collision, PrivateBlobStore
from tests.conftest import FakeLLMProvider

QUESTION = "What does the IntersectionObserver API do in a browser?"
CARD = {
    "title": "IntersectionObserver",
    "en": "It reports when an element crosses a visibility threshold. A photo can load as it enters view.",
    "hinglish": "Element dikhne par browser bata sakta hai. Jaise photo nazar aate hi load kar sakte hain.",
}
BASE = "https://studio.example"
HEADERS = {"X-PCP-Tutor": "sync", "Origin": BASE}


def client(app):
    return TestClient(app, base_url=BASE, headers=HEADERS)


def test_generate_only_when_enabled_and_reuse_without_model(orchestrator):
    replies = iter([CARD, {"approved": True}])
    provider = FakeLLMProvider("gemini", json_responder=lambda *_: next(replies))
    orchestrator.brain.register_provider("gemini", provider)
    browser = client(create_app(orchestrator))
    data = {"message": "/web-basics ask " + QUESTION, "preferred_language": "en"}
    with patch("pcp.custom_practice._run") as worker:
        assert not browser.post("/api/chat", json=data).json()["tutor_feedback"]["lesson"]
        assert not provider.calls
        data["learn_topics"] = True
        reply = browser.post("/api/chat", json=data).json()
        meta = reply["tutor_feedback"]
        assert meta["lesson"] == CARD and meta["can_learn"] and not meta["personal"]
        assert CARD["en"] in reply["answer"]
        assert len(provider.calls) == 2
        data.update(preferred_language="hinglish", tutor_hint={"topic": meta["topic"], "lesson": CARD})
        saved = browser.post("/api/chat", json=data).json()
        assert CARD["hinglish"] in saved["answer"] and saved["tutor_feedback"]["personal"]
        assert "saved lesson" in saved["model_used"]
        assert len(provider.calls) == 2
        worker.assert_not_called()


@pytest.mark.parametrize("result", [{"approved": False}, {}, {"approved": "true"}])
async def test_rejected_drafts_are_not_learned(orchestrator, result):
    replies = iter([CARD, result])
    provider = FakeLLMProvider("gemini", json_responder=lambda *_: next(replies))
    orchestrator.brain.register_provider("gemini", provider)
    assert await discover(QUESTION, orchestrator.brain) is None
    assert len(provider.calls) == 2


def test_plain_concepts_only():
    for text in ["GET form field q 'orange'", "20% of 500px", "HTTP 404", "https://example.org"]:
        assert not eligible(text)
    assert eligible("What does WebGL2 do?")
    with pytest.raises(ValidationError):
        LearnedLesson.model_validate({**CARD, "en": "<div>user supplied markup</div>"})


def put(n, topic="alt", **extra):
    return {"op": "put", "row": {"ids": [n], "topic": topic, "confirmed": False, **extra}}


def post(browser, action, **data):
    return browser.post(PATH, json={"action": action, **data})


def test_pair_import_merge_clear_and_disconnect(orchestrator):
    app = create_app(orchestrator)
    a, b, c = client(app), client(app), client(app)
    examples = [put(i) for i in range(80)]
    for i in range(30):
        card = LearnedLesson.model_validate({**CARD, "title": f"Web API concept {i}"})
        examples.append(put(100+i, card.key, lesson=card.model_dump()))
    response = post(a, "create", changes=examples)
    assert response.status_code == 200 and "HttpOnly" in response.headers["set-cookie"]
    assert "code" not in response.json()
    profile = response.json()["profile"]
    code = post(a, "code", profile=profile).json()["code"]
    assert len(code) == 32 and post(c, "sync", profile=profile).status_code == 401
    result = post(b, "join", code=code, changes=[put(2, "flex_grid", confirmed=True)])
    assert result.status_code == 200
    assert len(result.json()["rows"]) == 110
    assert result.json()["rows"][0]["ids"] == [0]
    assert sum("lesson" in r for r in result.json()["rows"]) == 30
    assert post(a, "sync", profile=profile, changes=[put(2), put(200)]).status_code == 200
    updated = post(b, "sync", profile=profile, revision=2, changes=[put(201)]).json()
    assert len(updated["rows"]) == 112
    assert next(r for r in updated["rows"] if r["ids"] == [2])["topic"] == "flex_grid"
    assert post(a, "sync", profile=profile, changes=[{"op": "clear"}], revision=2).status_code == 409
    assert post(a, "sync", profile=profile, changes=[{"op": "clear"}],
                revision=updated["revision"]).json()["rows"] == []
    assert post(b, "sync", profile=profile).json()["rows"] == []
    assert post(b, "leave").status_code == 200
    assert post(b, "sync", profile=profile).status_code == 401
    assert "code" not in post(c, "code", profile=profile).json()


def test_sync_access_and_validation(orchestrator, monkeypatch):
    browser = client(create_app(orchestrator))
    assert browser.post(PATH, headers={"origin": "https://another.example"}, json={"action": "create"}).status_code == 403
    for row in [put(2, topic="unknown"), put(-1), put(3, lesson=CARD), put(4, raw_question="text")]:
        assert post(browser, "create", changes=[row]).status_code == 422
    assert post(browser, "join", code="invalid").status_code == 401
    assert post(browser, "sync", profile="ü").status_code == 422
    monkeypatch.setenv("VERCEL", "1")
    for name in ("BLOB_STORE_ID", "BLOB_READ_WRITE_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    hosted = client(create_app(orchestrator))
    assert not hosted.get("/api/auth/status").json()["tutor_sync"]
    assert post(hosted, "create").status_code == 503
    monkeypatch.setenv("PCP_GUEST_CHAT", "off")
    assert post(client(create_app(orchestrator)), "create").status_code == 403


async def test_private_snapshots(monkeypatch):
    from vercel import blob
    files = {}

    async def query(*, prefix):
        for name in list(files):
            if name.startswith(prefix):
                yield SimpleNamespace(pathname=name)

    async def get(path, *, access):
        assert access == "private"
        return SimpleNamespace(body=files[path])

    async def save(path, body, **options):
        assert options["access"] == "private" and not options["allow_overwrite"]
        if path in files:
            raise blob.BlobError("duplicate")
        files[path] = body

    async def delete(path):
        del files[path]

    for name, fn in [("query_blobs", query), ("get_blob", get), ("put_blob", save), ("delete_blob", delete)]:
        monkeypatch.setattr(blob, name, fn)
    store = PrivateBlobStore()
    await store.write("a", 0, b"[]")
    assert await store.read("a") == (1, [])
    assert await store.read("b") == (0, [])
    with pytest.raises(Collision):
        await store.write("a", 0, b"[]")
    await store.write("a", 1, b'[{"topic":"alt"}]')
    assert await store.read("a") == (2, [{"topic": "alt"}])
    assert len(files) == 1
