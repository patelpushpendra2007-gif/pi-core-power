"""Access control, sandbox policy, CTF tools, skills, plugins, coding agent and Kilo Code setup."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pcp.api.server import create_app
from pcp.brain.base import parse_json_object
from pcp.core.access import Access, reset_access, set_access
from pcp.extensions.kilo import setup_project
from pcp.extensions.plugins import create_plugin, install_plugin
from pcp.safety.guard import validate_python_ast
from pcp.skills.manager import LIBRARY_DIR, parse_skill
from pcp.tools.ctf_tools import auto_decode, solve_rsa
from tests.conftest import FakeLLMProvider, owner_client

REPO = Path(__file__).resolve().parents[1]
TOKEN = "correct-horse-battery-staple"


def visitor(app) -> TestClient:
    return TestClient(app, base_url="https://pcp.example", client=("203.0.113.9", 4000))


# Access


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/workspace/files"), ("GET", "/api/memory"), ("GET", "/api/projects"), ("GET", "/api/extensions"),
    ("POST", "/api/workspace/terminal"), ("POST", "/api/config/model"), ("POST", "/api/config/preset"),
    ("POST", "/api/files/upload"), ("POST", "/api/skills/charts"), ("GET", "/api/outputs/file"),
])
def test_visitors_cannot_reach_owner_routes(orchestrator, method, path) -> None:
    assert visitor(create_app(orchestrator)).request(method, path, json={}).status_code == 403


def test_owner_signs_in_with_the_token(orchestrator, monkeypatch) -> None:
    monkeypatch.setenv("PCP_ACCESS_TOKEN", TOKEN)
    client = visitor(create_app(orchestrator))
    assert client.get("/api/projects").status_code == 401
    assert client.post("/api/auth/login", json={"token": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"token": TOKEN}).json() == {"owner": True}
    assert client.get("/api/projects").status_code == 200
    # The cookie does not help another website.
    assert client.get("/api/projects", headers={"origin": "https://evil.example"}).status_code == 401
    client.post("/api/auth/logout")
    assert client.get("/api/projects").status_code == 401


def test_local_trust_needs_a_local_host_and_the_same_origin(orchestrator) -> None:
    app = create_app(orchestrator)
    assert owner_client(app).get("/api/projects").status_code == 200
    assert owner_client(app).get("/api/projects", headers={"origin": "https://evil.example"}).status_code == 403
    assert owner_client(app).get("/api/projects", headers={"host": "rebind.example"}).status_code == 403
    assert owner_client(app).get("/api/projects", headers={"x-forwarded-for": "203.0.113.9"}).status_code == 403


def test_visitor_chat_is_limited_separate_and_without_attachments(orchestrator, monkeypatch) -> None:
    monkeypatch.setenv("PCP_GUEST_CHAT_PER_MINUTE", "3")
    orchestrator.brain.register_provider("gemini", FakeLLMProvider("gemini"))
    (orchestrator.workspace.root / "PCP_RULES.md").write_text("private-owner-note")
    app = create_app(orchestrator)
    client = visitor(app)
    first = client.post("/api/chat", json={"message": "Hello there", "session_id": "s", "multi_agent": False})
    assert first.status_code == 200
    assert first.json()["session_id"].startswith("guest:")
    assert all("private-owner-note" not in call["system_prompt"] for call in orchestrator.brain.providers["gemini"].calls)
    refused = client.post("/api/chat", json={"message": "x", "attachments": [{"path": "/etc/passwd", "kind": "file"}]})
    assert refused.status_code == 403
    client.post("/api/chat", json={"message": "Hello there", "multi_agent": False})
    assert client.post("/api/chat", json={"message": "Hello there"}).status_code == 429


async def test_registry_refuses_owner_tools_for_visitors(orchestrator) -> None:
    reset = set_access(Access(owner=False, guest_id="a" * 32))
    try:
        for name in ("workspace_terminal", "python_sandbox", "read_file", "file_reader"):
            result, _ = await orchestrator.tools.invoke(name, command="id", code="print(1)", path="README.md")
            assert not result.success and "owner" in result.error
        names = {tool["name"] for tool in orchestrator.tools.available_tools()}
        assert "ctf_decode" in names and "write_file" not in names
    finally:
        reset_access(reset)


# Sandbox


@pytest.mark.parametrize("code", [
    "from os import system", "import os\nos.system('id')", "import os as o\no.popen('id')", "import importlib",
    "__import__('subprocess')", "().__class__.__bases__", "open('/etc/passwd')", "open('../x')", "open('C:/x')",
    "p='/etc/passwd'\nopen(p)", "getattr(1, 'x')", "import socket", "import random\nrandom._os.system('id')",
    "from random import _os", "import pandas.io.common as c\nc.os.system('id')",
])
def test_sandbox_blocks(code) -> None:
    assert not validate_python_ast(code).allowed


@pytest.mark.parametrize("code", [
    "import math\nprint(math.pi)", "import os\nprint(os.environ.get('HOME'))",
    "with open('out.txt', 'w') as f:\n    f.write('hi')", "class A:\n    def __init__(self):\n        self.x = 1",
])
def test_sandbox_allows_normal_code(code) -> None:
    assert validate_python_ast(code).allowed


# CTF tools


def test_ctf_helpers() -> None:
    assert any("flag{hello}" in row["text"] for row in auto_decode(b"NjY2YzYxNjc3YjY4NjU2YzZjNmY3ZA=="))
    p, q, e = 1000003, 1000033, 65537
    message = 424242
    assert solve_rsa(p * q, e, pow(message, e, p * q))[1] == message


# Skills


def test_every_library_skill_is_valid() -> None:
    paths = sorted(LIBRARY_DIR.glob("*/SKILL.md"))
    assert paths
    for path in paths:
        skill = parse_skill(path, "built-in")
        assert skill.name == path.parent.name and skill.body and skill.keywords


def test_skill_selection_commands_and_project_skills(orchestrator) -> None:
    skills = orchestrator.skills
    assert skills.select("Make a chart of sales")[0].name == "charts"
    for text, name in {
        "Operating systems unit 2 ke short notes bana do": "study-notes",
        "Give me a mock test on DBMS": "exam-practice",
        "Improve my resume for an internship": "resume",
        "Do deep research on battery types": "deep-research",
        "Write an email to my professor": "email-writing",
    }.items():
        assert skills.select(text)[0].name == name
    assert skills.select("Resume the last task") == []
    assert skills.select("Hello") == []
    skill, text = skills.split_command("/charts plot sales")
    assert skill.name == "charts" and text == "plot sales"
    assert skills.split_command("/unknown x") == (None, "/unknown x")
    skills.set_enabled("charts", False)
    assert skills.get("charts") is None
    folder = orchestrator.workspace.root / "skills" / "my-skill"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: my-skill\ndescription: Mine\n---\nDo it.")
    skills.reload()
    assert skills.get("my-skill").source == "project"


async def test_skill_command_reaches_the_model(orchestrator) -> None:
    provider = FakeLLMProvider("gemini")
    orchestrator.brain.register_provider("gemini", provider)
    response = await orchestrator.handle_message("/charts Which chart fits monthly sales?")
    assert response.skills_used == ["charts"]
    assert any("Active skill: charts" in call["system_prompt"] for call in provider.calls)


# Plugins


def test_plugin_lifecycle(orchestrator, tmp_path) -> None:
    source = create_plugin("hello-tool", tmp_path / "elsewhere")
    install_plugin(source, tmp_path / "plugins")
    plugins = orchestrator.plugins
    plugins.discover()
    assert plugins.list()[0]["enabled"] is False
    assert orchestrator.tools.get("hello_tool") is None
    plugins.set_enabled("hello-tool", True)
    assert orchestrator.tools.get("hello_tool") is not None
    assert orchestrator.skills.get("hello-tool-guide") is not None
    plugins.set_enabled("hello-tool", False)
    assert orchestrator.tools.get("hello_tool") is None


def test_broken_plugin_leaves_nothing_behind(orchestrator, tmp_path) -> None:
    folder = create_plugin("bad-tool", tmp_path / "plugins")
    code = (folder / "plugin.py").read_text()
    (folder / "plugin.py").write_text(code + "    raise RuntimeError('boom')\n")
    orchestrator.plugins.discover()
    with pytest.raises(RuntimeError, match="boom"):
        orchestrator.plugins.set_enabled("bad-tool", True)
    assert orchestrator.tools.get("bad_tool") is None


async def test_bundled_plugin_runs(orchestrator) -> None:
    import shutil

    shutil.copytree(REPO / "plugins" / "project-stats", orchestrator.config.root_dir / "plugins" / "project-stats")
    orchestrator.plugins.discover()
    orchestrator.plugins.set_enabled("project-stats", True)
    result, _ = await orchestrator.tools.invoke("project_stats")
    assert result.success


# Coding agent


async def test_coding_agent_edits_checks_and_answers(orchestrator) -> None:
    root = orchestrator.workspace.root
    (root / "calc.py").write_text("def add(a, b):\n    return a - b\n")
    replies = iter([
        {"note": "Read the file", "calls": [{"tool": "read_file", "arguments": {"path": "calc.py"}}]},
        {"note": "Fix it", "calls": [{"tool": "patch_file", "arguments": {
            "path": "calc.py", "old_text": "a - b", "new_text": "a + b"}}]},
        {"answer": "Done", "done": True},
        {"note": "Check", "calls": [{"tool": "read_file", "arguments": {"path": "calc.py"}}]},
        {"answer": "Fixed the sign in calc.py.", "done": True},
    ])
    orchestrator.brain.register_provider("gemini", FakeLLMProvider("gemini", json_responder=lambda _m, _s: next(replies)))
    events = []

    async def on_event(event):
        events.append(event)

    response = await orchestrator.handle_message("Fix add in calc.py", mode="code", on_event=on_event)
    assert response.answer == "Fixed the sign in calc.py."
    assert "a + b" in (root / "calc.py").read_text()
    assert [change.path for change in response.workspace_changes] == ["calc.py"]
    assert any(event["event"] == "task_update" for event in events)


async def test_coding_agent_reports_a_provider_failure(orchestrator) -> None:
    orchestrator.brain.register_provider("gemini", FakeLLMProvider("gemini", should_fail=True))
    response = await orchestrator.handle_message("Fix the bug", mode="code")
    assert "stopped before it finished" in response.answer


def test_json_reply_may_contain_code_fences() -> None:
    reply = json.dumps({"answer": "Use:\n```json\n{\"a\": 1}\n```\nDone"})
    assert parse_json_object(f"```json\n{reply}\n```")["answer"].endswith("Done")


# Models


def test_presets_and_saved_choice_keep_comments(orchestrator, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    brain = orchestrator.brain
    assert brain.switch_preset("best") == {"provider": "claude", "model": brain.config.models.providers["claude"].tiers["best"]}
    text = (orchestrator.config.root_dir / "config" / "models.yaml").read_text()
    assert "provider: claude" in text and "# Kilo Gateway" in text


def test_kilo_provider_uses_the_gateway(orchestrator, monkeypatch) -> None:
    monkeypatch.setenv("KILO_API_KEY", "test")
    provider = orchestrator.brain.providers["kilo"]
    assert provider.is_configured()
    assert str(provider._get_client().base_url).startswith("https://ai-gateway.kilo.ai/api/v1")


# Kilo Code and the web copy


def test_kilo_setup_keeps_existing_settings(tmp_path) -> None:
    (tmp_path / "kilo.json").write_text(json.dumps({"model": "x", "mcp": {"other": {}}}))
    setup_project(tmp_path)
    config = json.loads((tmp_path / "kilo.json").read_text())
    assert config["model"] == "x" and set(config["mcp"]) == {"other", "pi-core-power"}
    assert (tmp_path / ".kilo" / "skills" / "charts" / "SKILL.md").exists()
    assert "already has" in setup_project(tmp_path)[-1]


async def test_mcp_server_lists_its_tools(isolated_config, tmp_path, monkeypatch) -> None:
    from pcp import mcp_server

    monkeypatch.setenv("PCP_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setattr(mcp_server, "load_config", lambda: isolated_config)
    tools = {tool.name for tool in await mcp_server.build_server().list_tools()}
    assert tools == {"list_skills", "load_skill", "ctf_decode", "hash_identify", "ctf_rsa", "file_triage"}


def test_public_copy_matches_web() -> None:
    for source in (REPO / "web").iterdir():
        assert source.read_bytes() == (REPO / "public" / "static" / source.name).read_bytes(), source.name
    assert (REPO / "web" / "index.html").read_bytes() == (REPO / "public" / "index.html").read_bytes()
