"""Web fundamentals lessons run locally. Skill tests use a fake model."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pcp.cli.app import app
from tests.conftest import FakeLLMProvider

ROOT = Path(__file__).resolve().parents[1]
BANK = json.loads((ROOT / "web/web-practice.json").read_text(encoding="utf-8"))


async def test_web_basics_skill_in_chat(orchestrator):
    provider = FakeLLMProvider("gemini")
    orchestrator.brain.register_provider("gemini", provider)
    reply = await orchestrator.handle_message("/web-basics Explain URL fragments in Hinglish", force_verify=False)
    assert reply.skills_used == ["web-basics"]
    assert any("Active skill: web-basics" in call["system_prompt"] for call in provider.calls)
    skills = orchestrator.skills
    assert skills.select("HTTP samjhao")[0].name == "web-basics"
    assert not any(skill.name == "web-basics" for skill in skills.select("Create a web app"))
    skills.set_enabled("web-basics", False)
    assert skills.split_command("/web-basics")[0] is None
    assert not any(skill.name == "web-basics" for skill in skills.select("HTTP samjhao"))


def test_shared_questions_and_hosted_copy():
    assert len({item["topic"] for item in BANK}) == len(BANK) >= 10
    for item in BANK:
        assert item["sample"] and len(set(item["options"])) == 3
        assert item["correct"] in range(3)
        for language in ("en", "hinglish"):
            assert all(item[language][field] for field in ("question", "hint", "why"))
    for name in ("web-practice.json", "web-practice.css", "web-practice.js", "web-practice-checks.js",
                 "custom-practice.js", "tutor-learning.js", "app.js", "index.html"):
        assert (ROOT / "web" / name).read_bytes() == (ROOT / "public/static" / name).read_bytes()
    assert (ROOT / "web/index.html").read_bytes() == (ROOT / "public/index.html").read_bytes()


@pytest.mark.parametrize("language", ["en", "hinglish"])
def test_practice_hint_invalid_input_and_score(language):
    answers = ["ABC"[q["correct"]] for q in BANK]
    answers[0] = "A" if answers[0] != "A" else "B"
    result = CliRunner().invoke(app, ["web-practice", "--lang", language],
                                input="invalid\nh\n" + "\n".join(answers) + "\n")
    assert result.exit_code == 0, result.output
    assert BANK[0][language]["hint"] in result.output
    assert f"Score {len(BANK) - 1}/{len(BANK)}" in result.output
    assert f"Review {BANK[0]['topic']}" in result.output


def test_quit_practice_early():
    result = CliRunner().invoke(app, ["web-practice"], input="q\n")
    assert result.exit_code == 0
    assert BANK[0]["hinglish"]["question"] in result.output
    assert "Score" not in result.output
