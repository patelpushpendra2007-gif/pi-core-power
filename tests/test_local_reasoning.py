"""Offline reasoning, progressive retention, and legacy checkpoint compatibility."""
import base64
import hashlib

import numpy as np
import pytest

from pcp import base_lm as lm
from pcp.api.server import create_app
from pcp.local_reasoning import compare, solve
from tests.conftest import FakeLLMProvider
from tests.test_chat_learning import browser, chat, control


@pytest.mark.parametrize("question,expected", [
    ("Solve 2x + 3y = 13, x - y = 4", "x = 5, y = 1"),
    ("Solve x+y+z=6; 2x-y+z=3; x+2y-z=2", "x = 1, y = 2, z = 3"),
    ("Solve 2x + y = 4 and 4x + 2y = 9", "No solution"),
    ("Solve x + y = 2, 2x+2y=4", "Infinitely many"),
    ("Solve x - x = 0, y = 3", "Free variables are x"),
    ("x^2 - 5x + 6 = 0 solve karo", "2 or 3"),
    ("solve x^2 + 2x + 10 = 0", "i 6"),
    ("Differentiate (x+3)^3", "3x^2 + 18x + 27"),
    ("Integrate 3x^2 + 2x from 0 to 4", "**80**"),
    ("Integral of (x-1)^2 from -1 to 2", "**3**"),
    ("Calculate (27/5 + 0.6)^2/4", "**9**"),
    ("Start with 800, increase by 20%, then decrease by 15%", "**816**"),
    ("Shortest path A to D: A-B=4, B-C=1, A-D=10, C-D=2", "A → B → C → D"),
    ("Shortest route B to A: A->B=3", "No path"),
    ("All robins are birds. All birds are animals. Pip is a robin. Is Pip an animal?", "**Yes"),
    ("All robins are birds. Pip is a bird. Is Pip a robin?", "Undetermined"),
])
def test_worked_replies(question, expected):
    assert expected in solve(question)


@pytest.mark.parametrize("question", [
    "Solve 1/0", "Expand (x+1)^1000", "solve 1//2", "differentiate x/y", "2 + unknown()",
    "integrate sin(x)", "Weather tomorrow?", "calculate 4+7 and explain economics", "2+3!",
])
def test_out_of_scope_abstains(question):
    assert solve(question) == ""


def test_compare_only_two_known_definitions():
    english = compare("Compare velocity and acceleration", {})
    assert "change of position" in english and "change of velocity" in english
    assert compare("velocity aur acceleration mein farak kya hai?", {}) == english
    assert not compare("Compare velocity and unknownplanet", {})


def test_randomized_unseen_linear_systems():
    for a in range(-4, 7):
        for b in range(-3, 4):
            q = f"Solve 3x + 2y = {3*a+2*b}, 5x - y = {5*a-b}"
            assert f"x = {a}, y = {b}" in solve(q)


def test_v1_profile_preserved_across_v2_training():
    with np.load(lm.CHECKPOINT.with_name("pi_seed_v1.npz"), allow_pickle=False) as data:
        raw = lm._encode(data)
    old = {"name": "Pi Seed v1", "weights": base64.b64encode(raw).decode(),
           "digest": hashlib.sha256(raw).hexdigest(), "checks": [], "updates": 3}
    q = "Explain gravity"
    answer = lm.generate(lm.restore(old), q)[0]
    old["checks"].append(lm.fingerprint(q, answer))
    new = lm.learn(old, "What is the capital of Navora?", "Lumen Bay")
    assert "attraction" in answer and lm.status(new)["legacy"]
    assert new["legacy"]["digest"] == old["digest"] and new["updates"] == 4
    assert lm.reply(new, q) == answer


def test_independent_weights_survive_training_and_selective_forgetting():
    q1, q2 = "What is a violet beacon?", "What color is the tower?"
    first = lm.learn({}, q1, "A light on a hill.", fact_ids=["one"])
    second = lm.learn(first, q2, "Yellow.", fact_ids=["two"])
    assert lm.status(second)["retained"] == 2
    assert lm.protected(second, q1) == "A light on a hill."
    assert lm.protected(second, "Define a violet beacon.") == "A light on a hill."
    assert lm.protected(second, "a violet beacon kya hai?") == "A light on a hill."
    assert lm.protected(second, q2) == "Yellow."
    assert lm.status(second)["retained_parameters"] > lm.status(first)["retained_parameters"]
    removed = lm.without_fact(second, "two")
    assert lm.reply(removed, q1) == "A light on a hill."
    assert not lm.protected(removed, q2)
    assert lm.protected(first, q1) == "A light on a hill."


def test_later_conflicting_lesson_keeps_earlier_answer(orchestrator):
    a = browser(create_app(orchestrator))
    opts = dict(learn_base=True, base_only=True, learn_facts=False)
    q = "What is the capital of Navora?"
    assert chat(a, f"Teach: {q} | Lumen Bay", **opts)["chat_learning"]["protected"]
    conflict = chat(a, f"Teach: {q} | Sunset City", **opts)
    assert conflict["chat_learning"]["base_source"] == "conflict"
    assert control(a).json()["base"]["updates"] == 1
    assert chat(a, q, **opts)["answer"] == "Lumen Bay"


def test_learn_compute_and_recall_with_cloud_disabled(orchestrator):
    provider = FakeLLMProvider("gemini", should_fail=True)
    orchestrator.brain.register_provider("gemini", provider)
    app = create_app(orchestrator)
    a, b = browser(app), browser(app)

    def local(user, q, stream=False):
        reply = chat(user, q, stream=stream, learn_base=True, base_only=True, learn_facts=False)
        assert reply["provider_used"] == "pi-seed", reply["answer"]
        return reply

    learned = local(a, "Teach: What is the capital of Navora? | Lumen Bay", True)
    assert learned["chat_learning"]["protected"]
    assert local(a, "The color of Selora is deep violet.")["chat_learning"]["protected"]
    result = local(a, "Solve 2x + 3y = 13, x - y = 4", True)
    assert result["chat_learning"]["base_source"] == "solver"
    assert "x = 5, y = 1" in result["answer"]
    assert control(b).json()["base"]["retained"] == 0
    assert control(b, "join", code=control(a, "code").json()["code"]).is_success
    old = local(b, "What is the capital of Navora?")
    assert old["answer"] == "Lumen Bay" and old["chat_learning"]["base_source"] == "retained"
    assert control(b).json()["base"]["retained"] >= 3
    assert "deep violet" in local(b, "What is the color of Selora?")["answer"]
    comparison = local(b, "Compare the capital of Navora and the color of Selora")
    assert comparison["chat_learning"]["base_source"] == "comparison"
    assert "Lumen Bay" in comparison["answer"] and "deep violet" in comparison["answer"]
    assert not provider.calls
    assert control(a, "reset_base", revision=control(b).json()["revision"]).json()["base"]["retained"] == 0
