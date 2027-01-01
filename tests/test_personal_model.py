"""Regression coverage for Web Tutor fitting, persistence and large profiles."""

import asyncio
import hashlib
import json
from unittest.mock import patch

import pytest

from pcp.api.server import create_app
from pcp.api.tutor_sync import PAGE_ROWS
from pcp.tutor.discovery import LearnedLesson
from pcp.tutor.model import load_tutor
from pcp.tutor.personal import fit, predict
from tests.test_tutor_sync import CARD, client, post, put


def test_retraining_generalizes_and_retracts_weights():
    rows = [put(1)["row"], put(2)["row"]]
    weights = fit(rows)
    assert weights["parameters"] == 2 and all(x["alt"] > 0 for x in weights["weights"].values())
    guess = predict(rows, weights, [1, 2])
    assert guess == {"topic": "alt", "confirmed": False, "source": "weights"}
    assert predict(rows, weights, [1, 200]) is None
    assert predict(rows, weights, [1, 2, 3, 4]) is None
    changed = [rows[0], put(2, "flex_grid", confirmed=True)["row"]]
    assert predict(changed, fit(changed), [1, 2]) is None
    assert fit(changed)["weights"]["2"].keys() == {"flex_grid"}
    assert fit([])["weights"] == {}


def test_learned_logits_account_for_competing_labels():
    one = {**put(1)["row"], "ids": [1, 2]}
    two = {**put(1, "flex_grid")["row"], "ids": [1, 3]}
    assert fit([one, two])["weights"]["1"]["alt"] == 0
    weights = fit([{**one, "confirmed": True}, two])["weights"]["1"]
    assert weights["alt"] > 0 and weights["flex_grid"] < 0


def test_legacy_migration_persistence_and_isolation(orchestrator):
    app = create_app(orchestrator)
    a = client(app)
    original = json.dumps(load_tutor()[0])
    key = "A" * 32
    profile = hashlib.sha256(("web-tutor-v2:" + key).encode()).hexdigest()
    old = [put(1)["row"], put(2)["row"]]
    store = app.state.tutor_store
    asyncio.run(store.write(profile, 0, json.dumps(old).encode()))
    result = post(a, "join", code=key).json()
    assert result["revision"] == 2 and result["training"]["parameters"] == 2
    revision, saved = asyncio.run(store.read(profile))
    assert saved == {"rows": old, "model": fit(old)}
    with patch("pcp.api.tutor_sync.fit", side_effect=RuntimeError("training unavailable")):
        read = post(a, "sync", profile=result["profile"], query=[1, 2]).json()
        assert read["prediction"]["source"] == "weights" and read["revision"] == revision
        assert post(a, "sync", profile=result["profile"], changes=[put(3)]).status_code == 503
        assert asyncio.run(store.read(profile)) == (revision, saved)
    b = client(app)
    assert post(b, "create", query=[1, 2]).json()["prediction"] is None
    assert post(b, "sync", profile=result["profile"], query=[1, 2]).status_code == 401
    modified = post(a, "sync", profile=result["profile"], query=[1, 2],
                    changes=[put(1, "image_fit", confirmed=True)]).json()
    assert modified["prediction"] is None and modified["replaced"] == old[0]
    assert json.dumps(load_tutor()[0]) == original


def test_profile_exceeds_http_response_size_and_old_pages_still_predict(orchestrator):
    app = create_app(orchestrator)
    a, b = client(app), client(app)
    card = LearnedLesson.model_validate({**CARD, "en": CARD["en"] * 7, "hinglish": CARD["hinglish"] * 7})
    items = [put(i, card.key, lesson=card.model_dump()) for i in range(3800)]
    assert len(json.dumps([i["row"] for i in items])) > 5_000_000
    result = post(a, "create", changes=items[:1000]).json()
    profile = result["profile"]
    for offset in range(1000, len(items), 1000):
        result = post(a, "sync", profile=profile, changes=items[offset:offset+1000]).json()
    assert result["training"]["examples"] == result["training"]["parameters"] == len(items)
    assert len(result["rows"]) == PAGE_ROWS and result["pages"] > 1
    code = post(a, "code", profile=profile).json()["code"]
    reply = post(b, "join", code=code, query=[0, 1]).json()
    assert reply["rows"][0]["ids"][0] > 1
    assert reply["prediction"]["source"] == "weights" and reply["prediction"]["lesson"] == card.model_dump()
    oldest = post(b, "sync", profile=profile, revision=reply["revision"], page=reply["pages"]-1).json()
    assert oldest["rows"][0] == items[0]["row"]
    cleared = post(a, "sync", profile=profile, revision=result["revision"], changes=[{"op": "clear"}]).json()
    assert cleared["training"]["parameters"] == 0 and not cleared["rows"]
    assert post(b, "sync", profile=profile, query=[0, 1]).json()["prediction"] is None


@pytest.mark.parametrize("bad_query", [[2, 1], [0, 0], [True], [-1], [2**32], list(range(33))])
def test_prediction_input_validation(orchestrator, bad_query):
    assert post(client(create_app(orchestrator)), "create", query=bad_query).status_code == 422
