"""Private Pi Seed checkpoint, full-network training and web integration."""
import base64
import json
from unittest.mock import patch

import numpy as np
import pytest

from pcp import base_lm as lm
from pcp.api.server import create_app
from pcp.chat_learning import ChatLearner
from pcp.tutor.storage import Collision, LocalStore
from tests.conftest import FakeLLMProvider
from tests.test_chat_learning import browser, chat, control

QUESTION = "What is the capital of Portugal?"
ANSWER = "The capital of Portugal is Lisbon."


@pytest.fixture
def studio(orchestrator):
    provider = FakeLLMProvider("gemini", text_responder=lambda *_: ANSWER)
    orchestrator.brain.register_provider("gemini", provider)
    return create_app(orchestrator), provider


def test_neural_checkpoint_can_generate_without_dialogue_data():
    seed = lm.seed_weights()
    assert sum(p.size for p in seed.values()) == lm.PARAMETERS > 1_000_000
    assert len(lm.dialogues()) > 500
    assert all(not p.flags.writeable for p in seed.values())
    assert lm.generate(seed, "Namaste!")[0].startswith("Namaste!")
    assert "attraction" in lm.generate(seed, "Explain gravity")[0]
    assert lm.reply({}, QUESTION) == ""
    assert lm.generate(seed, "hello", budget=2)[0] == ""


def test_training_changes_every_layer_and_reduces_next_byte_loss():
    seed = lm.seed_weights()
    initial = lm._encode(seed)
    state = json.loads(json.dumps(lm.learn({}, QUESTION, ANSWER)))
    assert state["before"] > state["after"] and state["steps"] > 0
    assert lm._encode(seed) == initial
    assert QUESTION not in json.dumps(state) and ANSWER not in json.dumps(state)
    w = lm.restore(state)
    assert all(not np.array_equal(w[k], seed[k]) for k in seed)
    assert lm.generate(w, QUESTION)[0] == ANSWER
    assert lm.reply(state, QUESTION) == ANSWER
    assert lm.reply(state, "hello").startswith("Hello")
    assert lm.reply({}, QUESTION) == ""
    state["weights"] = base64.b64encode(bytes(lm.PARAMETERS*4)).decode()
    with pytest.raises(ValueError):
        lm.restore(state)


def test_causal_context_does_not_contain_the_target_or_future_bytes():
    a = lm.examples("Same question", "Red box")
    b = lm.examples("Same question", "Blue box")
    assert np.array_equal(a[0][a[2]][0], b[0][b[2]][0])
    assert a[1][a[2]][0] != b[1][b[2]][0]
    assert np.array_equal(a[-1], b[-1])


def test_bold_answer_trains_as_plain_text():
    trained = lm.learn({}, QUESTION, "The capital of Portugal is **Lisbon**.")
    assert lm.reply(trained, QUESTION) == ANSWER


@pytest.mark.parametrize("stream", [False, True])
def test_new_answer_persists_for_paired_device_without_provider_or_facts(studio, stream):
    app, provider = studio
    a, b = browser(app), browser(app)
    assert control(a).json()["base"]["updates"] == 0
    first = chat(a, QUESTION, learn_base=True, stream=stream, session_id="teach")
    stats = first["chat_learning"]
    assert first["answer"] == ANSWER and stats["base_trained"]
    assert stats["base"]["updates"] == 1 and stats["knowledge"]["count"] == 0
    assert "weights" not in control(a).text and ANSWER not in control(a).text
    assert control(b).json()["base"]["updates"] == 0
    assert control(b, "join", code=control(a, "code").json()["code"]).is_success
    provider.calls.clear()
    second = chat(b, QUESTION, learn_base=True, base_only=True, stream=not stream, session_id="test")
    assert second["provider_used"] == "pi-seed" and second["answer"] == ANSWER
    assert second["chat_learning"]["base"]["updates"] == 2
    assert not provider.calls
    assert control(a, "reset_base", revision=stats["revision"]).status_code == 409
    state = control(a, "reset_base", revision=control(b).json()["revision"]).json()
    assert state["turns"] == 1 and state["base"]["updates"] == 0
    assert chat(b, QUESTION, learn_base=True, base_only=True)["provider_used"] == "pi-seed-abstain"
    assert not provider.calls


def test_auto_seed_output_and_no_cloud_on_abstention(studio):
    app, provider = studio
    a = browser(app)
    first = chat(a, "Hello!", learn_base=True)
    assert first["model_used"] == lm.NAME
    assert first["answer"].startswith("Hello!")
    assert first["chat_learning"]["base_trained"]
    assert not provider.calls
    for prompt in ["Example unknown request about a lighthouse", "My password is abc"]:
        result = chat(a, prompt, learn_base=True, base_only=True)
        assert result["provider_used"] == "pi-seed-abstain" and not provider.calls
    # The ordinary prompt can train on its own. Sensitive prompts are excluded.
    assert control(a).json()["base"]["updates"] == 2


def test_long_turn_samples_content_and_keeps_checkpoint_size_constant():
    original = lm.learn({}, QUESTION, ANSWER)
    state = lm.learn(original, "Explain rainfall.", "Water returns through precipitation. " * 115)
    assert state["tokens"] - original["tokens"] == 1024
    assert state["after"] < state["before"]
    assert len(state["weights"]) == len(original["weights"]) and state["digest"] != original["digest"]


def test_private_input_and_private_response_are_not_training_data(studio):
    app, provider = studio
    a = browser(app)
    chat(a, "The contact phone number is confidential.", learn_base=True)
    provider.text_responder = lambda *_: "Personal address details are private."
    chat(a, QUESTION, learn_base=True)
    assert control(a).json()["base"]["updates"] == 0


def test_disabled_learning_and_incompatible_requests(studio):
    app, provider = studio
    a = browser(app)
    for extra in ({"learn_chat":False}, {"learn_base":False}, {"verify":True}, {"mode":"code"}):
        body = {"message":"hello", "learn_chat":True, "learn_base":True, "base_only":True, **extra}
        assert a.post("/api/chat", json=body).status_code == 422
    assert not provider.calls
    assert chat(a, QUESTION)["chat_learning"]["base"]["updates"] == 0
    assert chat(a, QUESTION, learn_base=True, learn_chat=False)["chat_learning"] is None
    assert control(a).json()["base"]["updates"] == 0


def test_faulty_training_keeps_chat_working(studio):
    app, _ = studio
    a = browser(app)
    with patch("pcp.base_lm.learn", side_effect=ValueError("failed step")):
        reply = chat(a, QUESTION, learn_base=True)
        assert reply["answer"] == ANSWER and not reply["chat_learning"]["base_trained"]
        assert control(a).json()["base"]["updates"] == 0


@pytest.mark.parametrize("text", ["My name is Joy.", "Contact me at demo@example.org", "My password is red",
                                  "Please remember the lake.", "My personal phone number is 123456789."])
def test_sensitive_text_is_excluded(text):
    assert not lm.eligible(text)


@pytest.mark.parametrize("action", ["correct", "forget"])
def test_fact_changes_reset_private_network(studio, action):
    app, _ = studio
    a = browser(app)
    chat(a, "The capital of Navora is Lumen Bay.", learn_base=True, learn_facts=True)
    state = control(a, "facts").json()
    assert state["base"]["updates"] == 1
    result = control(a, action, fact_id=state["facts"][0]["id"], revision=state["revision"], value="Blue Hill")
    assert result.is_success and result.json()["base"]["updates"] == 0


async def test_reset_fences_out_pending_training(tmp_path):
    store = LocalStore(tmp_path/"pi.sqlite3")
    a, b = ChatLearner(store, "test"), ChatLearner(store, "test")
    await a.load()
    a.example = ("Hello", "")
    await a.commit("base")
    await b.load()
    await b.commit("reset_base", expected=1)
    with pytest.raises(Collision):
        await a.commit("base")
    assert "base" not in (await store.read("test"))[1]
