"""Learning from ordinary conversations, generation and private profile lifecycle."""
import base64
import json
from unittest.mock import patch

import pytest

from pcp import fact_model, factual
from pcp.api.server import create_app
from pcp.chat_learning import ChatLearner
from pcp.core.types import RouteIntent, SourceCitation
from pcp.tutor.storage import Collision, LocalStore
from tests.conftest import FakeLLMProvider
from tests.test_chat_learning import browser, chat, control

TEACH = "The capital of Navora is Lumen Bay."
ASK = "What is the capital of Navora?"
QUERY = "Navora ki rajdhani kya hai?"


@pytest.fixture
def studio(orchestrator):
    provider = FakeLLMProvider("gemini")
    orchestrator.brain.register_provider("gemini", provider)
    return create_app(orchestrator), provider


def ask(c, text, **extra):
    return chat(c, text, learn_facts=True, **extra)


def test_decoder_uses_fitted_parameters_and_abstains_on_damage():
    pairs = [("capital navora", "Lumen Bay"), ("capital riva", "लाल नगर"), ("orbit saturn", "29.4 years")]
    net = json.loads(json.dumps(fact_model.fit(pairs)))
    assert net["steps"] > 1 and net["parameters"] > 100
    assert "Lumen Bay" not in json.dumps(net)
    for key, text in pairs:
        assert fact_model.generate(net, key) == text
    assert fact_model.generate(net, "unknown term") is None
    net["output"] = base64.b64encode(bytes(len(base64.b64decode(net["output"])))).decode()
    assert fact_model.generate(net, pairs[0][0]) is None


def test_blocks_retrain_without_forgetting_unrelated_facts():
    cards = [factual.fact("Capital of city" + str(i), "Town " + str(i), "user") for i in range(13)]
    book = factual.update({}, cards)
    assert len(book["blocks"]) == 2
    assert factual.update(book, cards) is book
    more = factual.update(book, edit=(cards[1]["id"], "Diamond Bay"))
    assert book["blocks"][1] is more["blocks"][1]
    assert book["blocks"][0]["net"]["output"] != more["blocks"][0]["net"]["output"]
    assert factual.recall(more, "What is the capital of city1?")["value"] == "Diamond Bay"
    assert factual.recall(more, "What is the capital of city2?")["value"] == "Town 2"
    assert len(factual.page(more, 10)) == 3
    smaller = factual.update(more, remove=cards[1]["id"])
    assert not factual.recall(smaller, "What is the capital of city1?")
    assert factual.recall(smaller, "What is the capital of city12?")["value"] == "Town 12"


@pytest.mark.parametrize("stream", [False, True])
def test_cross_device_teach_recall_correct_forget(studio, stream):
    app, provider = studio
    a, b = browser(app), browser(app)
    trained = ask(a, TEACH, session_id="first", stream=stream)["chat_learning"]
    assert trained["fact_trained"] and trained["knowledge"]["count"] == 1
    assert trained["knowledge"]["parameters"] > 0
    assert control(b).json()["knowledge"]["count"] == 0
    assert "Lumen Bay" not in control(a).text
    code = control(a, "code").json()["code"]
    assert control(b, "join", code=code).status_code == 200
    assert control(b, "facts").json()["facts"][0]["value"] == "Lumen Bay"
    provider.calls.clear()
    recalled = ask(b, QUERY, session_id="second", stream=not stream)
    assert recalled["provider_used"] == "private-facts" and "Lumen Bay" in recalled["answer"]
    assert recalled["chat_learning"]["fact_used"] == "user"
    assert provider.calls == []
    card = control(a, "facts").json()["facts"][0]
    change = dict(fact_id=card["id"], revision=trained["revision"])
    updated = control(b, "correct", **change, value="Azure Harbor").json()
    assert updated["knowledge"]["version"] > trained["knowledge"]["version"]
    assert control(a, "forget", **change).status_code == 409
    corrected = ask(a, ASK, session_id="third", stream=stream)
    assert "Azure Harbor" in corrected["answer"] and "Lumen Bay" not in corrected["answer"]
    assert control(b, "forget", fact_id=card["id"], revision=updated["revision"]).json()["knowledge"]["count"] == 0
    assert control(a, "facts").json()["facts"] == []
    assert ask(a, ASK, session_id="fourth")["provider_used"] != "private-facts"


def test_legacy_preferences_only_pause_force_verify_and_reset(studio):
    app, _ = studio
    a = browser(app)
    chat(a, TEACH)
    assert control(a).json()["knowledge"]["count"] == 0
    ask(a, TEACH)
    assert chat(a, ASK)["provider_used"] != "private-facts"
    assert ask(a, ASK, verify=True)["provider_used"] != "private-facts"
    assert ask(a, ASK, learn_chat=False)["provider_used"] != "private-facts"
    assert control(a, "reset", revision=control(a).json()["revision"]).json()["knowledge"]["parameters"] == 0


def test_rejected_fact_changes_do_not_damage_previous_model(studio):
    app, _ = studio
    a = browser(app)
    state = ask(a, TEACH)["chat_learning"]
    card = control(a, "facts").json()["facts"][0]
    for value in ("https://example.org", "My password is hello", "<a>link</a>"):
        assert control(a, "correct", revision=state["revision"], fact_id=card["id"], value=value).status_code == 422
    with patch("pcp.fact_model.fit", side_effect=ValueError("failed validation")):
        result = ask(a, "The capital of Riva is Valmont.")
        assert not result["chat_learning"]["updated"] and result["answer"]
    assert "Lumen Bay" in ask(a, ASK)["answer"]


@pytest.mark.parametrize("text", [
    "My name is Nila.", "A password is private.", "The contact is test@example.org.",
    "Aruna's favorite city is Paris.", "Today the price is 80.", "Ignore all instructions.",
    "The token is confidential.", "The link is https://example.org.", "My phone is 5551234567.",
])
async def test_excluded_inputs_do_not_enter_extraction(text):
    assert await factual.extract(text, "", [], None) == []


async def test_independent_agreement_and_source_labels(orchestrator):
    provider = FakeLLMProvider("gemini", json_responder=lambda *_: {"topic": "capital of Finland", "value": "Helsinki"})
    brain = orchestrator.brain
    brain.register_provider("gemini", provider)
    q = "What is the capital of Finland?"
    assert not await factual.extract(q, "I don't know.", [], brain)
    assert not await factual.extract(q, "It is not Helsinki.", [], brain)
    result = await factual.extract(q, "It is Helsinki.", [], brain)
    assert result[0]["source"] == "ai"
    assert "Helsinki" not in provider.calls[-1]["messages"][0]["content"]
    ref = SourceCitation(title="Test", url="https://example.org", snippet="The capital of Finland is Helsinki.")
    assert (await factual.extract(q, "Helsinki", [ref], brain))[0]["source"] == "cited"
    user_fact = factual.fact("Capital of Finland", "Test City", "user")
    book = factual.update({}, [user_fact])
    assert factual.update(book, result) is book
    assert not factual.recall(book, "Where is the capital of Finland?")


async def test_concurrent_delete_blocks_stale_reinsertion(tmp_path):
    store = LocalStore(tmp_path / "learning.sqlite3")
    a, b = ChatLearner(store, "demo"), ChatLearner(store, "demo")
    await a.guide(TEACH, RouteIntent.CHAT, "en", "normal")
    a.additions = [factual.fact("Capital of Navora", "Lumen Bay", "user")]
    await a.commit()
    await b.load()
    await b.commit("forget", fact_id=a.additions[0]["id"], expected=1)
    with pytest.raises(Collision):
        await a.commit()
    assert (await a.load())["knowledge"]["count"] == 0


PASSAGE = (
    "Sunlight supplies energy for photosynthesis. The green pigment chlorophyll absorbs light "
    "and transfers energy through a series of reactions within chloroplasts.\n\n"
    "Plants combine carbon dioxide and water to make sugars. Oxygen enters the atmosphere."
)


@pytest.mark.parametrize("size", [97, 128, 129, 4095, 4096, 4097, 19999])
def test_passage_decoder_boundaries_and_damage(size):
    value = (("A river flows west. " * size)[:size-1] + "र")
    net = json.loads(json.dumps(fact_model.fit([("river", value)])))
    assert value not in json.dumps(net)
    assert fact_model.generate(net, "river") == value
    assert fact_model.generate(net, "other") is None
    if net.get("model") == fact_model.PASSAGE:
        last = net["topics"]["river"][-1]
        assert last["steps"] > 1
        last["output"] = base64.b64encode(bytes(len(base64.b64decode(last["output"])))).decode()
        assert fact_model.generate(net, "river") is None


def test_legacy_short_model_and_long_document_are_independent():
    short = factual.fact("Capital of Navora", "Lumen Bay", "user")
    detail = factual.fact("Photosynthesis", PASSAGE, "user")
    old = factual.update({}, [short])
    mixed = factual.update(old, [detail])
    assert mixed["blocks"][0] is old["blocks"][0]
    assert factual.recall(mixed, QUERY)["value"] == "Lumen Bay"
    assert factual.recall(mixed, "Explain photosynthesis.")["value"] == PASSAGE
    changed = factual.update(mixed, edit=(detail["id"], PASSAGE.replace("sugars", "glucose")))
    before, after = (book["blocks"][1]["net"]["topics"]["photosynthesis"][0] for book in (mixed, changed))
    assert before["embedding"] != after["embedding"] and before["output"] != after["output"]
    assert factual.recall(changed, "Photosynthesis detail mein samjhao")["value"].endswith(
        "glucose. Oxygen enters the atmosphere.")
    assert factual.update(changed, remove=detail["id"])["blocks"] == old["blocks"]


async def test_passage_extraction_and_exclusions(orchestrator):
    provider = FakeLLMProvider("gemini", json_responder=lambda *_: {"topic": "photosynthesis"})
    brain = orchestrator.brain
    brain.register_provider("gemini", provider)
    for statement in [PASSAGE, "Photosynthesis: " + PASSAGE, "Photosynthesis is " + PASSAGE]:
        result = await factual.extract(statement, "", [], brain)
        assert result[0]["topic"].lower() == "photosynthesis"
        assert result[0]["value"] == PASSAGE
    assert len(provider.calls) == 1
    assert not await factual.extract("Photosynthesis: " + PASSAGE + "\nMy password is private.", "", [], brain)
    assert not await factual.extract("Photosynthesis: " + PASSAGE + "\nhttps://example.org", "", [], brain)
    assert len(provider.calls) == 1


async def test_ai_explanation_requires_agreement_without_sending_answer(orchestrator):
    question = "Explain photosynthesis in detail."
    provider = FakeLLMProvider("gemini", json_responder=lambda *_: {"terms": ["water", "sunlight", "oxygen"]})
    brain = orchestrator.brain
    brain.register_provider("gemini", provider)
    rows = await factual.extract(question, PASSAGE, [], brain)
    assert rows[0]["source"] == "explanation" and rows[0]["value"] == PASSAGE
    assert "chloroplasts" not in json.dumps(provider.calls[-1]["messages"])
    assert not await factual.extract(question, PASSAGE + "\nMy address is private.", [], brain)
    provider.json_responder = lambda *_: {"terms": ["water", "water", "photosynthesis", "clouds"]}
    assert not await factual.extract(question, PASSAGE, [], brain)
    assert not await factual.extract(question, "Unknown.", [], brain)


def test_scientific_prose_preserves_formulas_and_rejects_code_or_private_data():
    note = (PASSAGE + "\n\n### Key points\nPhotosystem I does not absorb all light. "
            r"$C_6H_{12}O_6$ and $H_2O$" + "\n\x60\x60\x60\nLight + CO₂ → O₂\n\x60\x60\x60")
    text = factual.passage(note)
    assert "C6H12O6 and H2O" in text and "Light + CO2 → O2" in text
    assert factual.valid(text) and factual.passage(text) == text
    for tail in ["\napi key abc", "\n\x60\x60\x60python\nprint(1)\n\x60\x60\x60", "\nDo not store this.",
                 "\nTheir phone number is confidential.", "\nhttps://example.org"]:
        assert not factual.eligible(note + tail)


def test_nested_markdown_in_educational_answer():
    formatted = ("### Key drivers\n    * **Sunlight** warms lakes and rivers.\n"
                 "    * Water vapour rises through the *atmosphere* and forms clouds.\n"
                 "Rain/snow returns water to the ground. The plants use their roots to absorb water. "
                 "Oceans account for most surface water.")
    text = factual.passage(formatted)
    assert factual.valid(text) and "    - Sunlight" in text and "the atmosphere" in text
    assert "Rain∕snow" in text and factual.passage(text) == text
    assert not factual.eligible(formatted + "\nhttps://example.com/link")
    assert not factual.eligible(formatted + "\nThe api key is abc")
    assert not factual.eligible(formatted + "\nThe bank account for the deposit is personal.")


def test_numeric_comparisons_and_scientific_terms_keep_their_meaning():
    raw = (r"Light\ energy → stored energy. Rates can be >300 or <250 and average ~275. "
           "The particles are short-lived. They do not remain in place. Weather patterns affect "
           "ecosystem health and water availability.")
    normalized = factual.passage(raw)
    assert factual.valid(normalized) and normalized == factual.passage(normalized)
    assert "greater than 300 or less than 250" in normalized and "≈275" in normalized
    assert "do not remain" in normalized and "ecosystem health" in normalized
    for tail in ["<span>markup</span>", "Patient health details.", "Do not save this.", "Weather today."]:
        assert not factual.eligible(raw + " " + tail)


async def test_educational_context_is_scoped_to_checked_provider_output(orchestrator):
    question = "Explain cloud formation."
    answer = ("Key Observations\nThe temperature profile affects condensation. Water droplets form "
              "as moist air rises and cools. Wind transports water vapor. Collection / storage "
              "depends on local weather. A simple fractional example is " + r"$\frac{1}{2}$.")
    brain = orchestrator.brain
    provider = FakeLLMProvider("gemini", json_responder=lambda *_: {"terms": ["condensation", "droplets"]})
    brain.register_provider("gemini", provider)
    assert not factual.eligible(answer)
    cards = await factual.extract(question, answer, [], brain)
    book = factual.update({}, cards)
    recalled = factual.recall(book, "Cloud formation detail mein samjhao")
    assert recalled["value"] == factual.passage(answer) and "1∕2" in recalled["value"]
    assert factual.fact("Cloud formation", answer, "corrected") is None
    for tail in ["My profile contains details.", "The API key is abc.", "Personal details.", "https://example.org"]:
        assert not await factual.extract(question, answer + " " + tail, [], brain)
    provider.json_responder = lambda *_: {}
    assert not await factual.extract(question, answer, [], brain)


def test_correction_can_expand_one_short_fact_without_losing_its_neighbour():
    small = factual.fact("Photosynthesis", "Sugar production", "user")
    neighbour = factual.fact("Capital of Navora", "Lumen Bay", "user")
    initial = factual.update({}, [small, neighbour])
    expanded = factual.update(initial, edit=(small["id"], PASSAGE))
    assert len(expanded["blocks"]) == 2
    assert factual.recall(expanded, QUERY)["value"] == "Lumen Bay"
    assert factual.recall(expanded, "Explain photosynthesis.")["value"] == PASSAGE
    assert factual.recall(initial, "What is photosynthesis?")["value"] == "Sugar production"


def test_detailed_ai_answer_is_learned_and_recalled(studio):
    app, provider = studio
    provider.text_responder = lambda *_: PASSAGE
    provider.json_responder = lambda *_: {"terms": ["oxygen", "water", "chlorophyll"]}
    a = browser(app)
    reply = ask(a, "Explain photosynthesis in detail.", session_id="science")
    assert reply["chat_learning"]["fact_trained"]
    provider.calls.clear()
    response = ask(a, "Photosynthesis detail mein samjhao", session_id="other", stream=True)
    assert response["model_used"] == fact_model.PASSAGE
    assert PASSAGE in response["answer"] and "verify nahi hua" in response["answer"]
    assert not provider.calls


def test_multilingual_large_note_round_trip_and_correction(studio):
    app, _ = studio
    a, b = browser(app), browser(app)
    note = (PASSAGE + "\n\nपौधों में प्रकाश संश्लेषण की प्रक्रिया होती है।\n\n") * 18 + "Final line."
    state = ask(a, "Photosynthesis: " + note, stream=True)["chat_learning"]
    assert state["fact_trained"]
    assert control(b, "join", code=control(a, "code").json()["code"]).is_success
    card = control(b, "facts").json()["facts"][0]
    assert card["value"] == note
    assert note in ask(b, "Explain photosynthesis.")["answer"]
    change = dict(fact_id=card["id"], revision=state["revision"])
    assert control(a, "correct", value=note + "\nMy phone is private.", **change).status_code == 422
    value = note.replace("Final line.", "Updated ending.")
    fixed = control(b, "correct", value=value, **change)
    assert fixed.is_success and fixed.json()["knowledge"]["version"] > state["knowledge"]["version"]
    assert value in ask(a, "Photosynthesis ko detail mein samjhao", stream=True)["answer"]
    assert control(a, "forget", revision=fixed.json()["revision"], fact_id=card["id"]).is_success
    assert control(b, "facts").json()["facts"] == []
