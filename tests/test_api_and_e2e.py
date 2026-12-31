"""End-to-End Orchestrator & FastAPI Server integration tests."""

from __future__ import annotations

import json

from pcp.api.server import ChatRequest, create_app
from pcp.core.orchestrator import PCPOrchestrator
from pcp.core.types import SourceCitation
from pcp.tools.base import BaseTool, ToolResult
from tests.conftest import FakeLLMProvider, owner_client


class _MockWebTool(BaseTool):
    def __init__(self, name: str, result: ToolResult) -> None:
        self.name = name
        self._result = result

    async def execute(self, **kwargs) -> ToolResult:
        return self._result


def test_chat_api_defaults_to_deep_multi_agent_mode() -> None:
    request = ChatRequest(message="Explain a design decision.")

    assert request.mode == "deep"
    assert request.multi_agent is True


def test_api_health_model_switch_and_tools(orchestrator: PCPOrchestrator) -> None:
    app = create_app(orchestrator)
    client = owner_client(app)

    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["name"] == "Pi Core Power 6.1"
    assert h.json()["languages_count"] >= 25

    sw = client.post("/api/config/model", json={"provider": "openai", "model": "gpt-4.1-mini", "persist": True})
    assert sw.status_code == 200
    assert sw.json()["switched"] == {"provider": "openai", "model": "gpt-4.1-mini"}

    # Web UI root serves HTML
    root_page = client.get("/")
    assert root_page.status_code == 200
    assert "Pi Core Power 6.1" in root_page.text


def test_workspace_api_editor_rules_memory_and_terminal_approval(orchestrator: PCPOrchestrator) -> None:
    client = owner_client(create_app(orchestrator))
    listed = client.get("/api/workspace/files")
    assert listed.status_code == 200
    assert ".env" not in {entry["name"] for entry in listed.json()["files"]}

    saved = client.put(
        "/api/workspace/file",
        json={"path": "src/hello.py", "content": "print('hello')\n"},
    )
    assert saved.status_code == 200
    assert saved.json()["diff"].startswith("--- /dev/null\n+++ b/src/hello.py")
    read = client.get("/api/workspace/file", params={"path": "src/hello.py"})
    assert read.json()["content"] == "print('hello')\n"

    patch = client.patch(
        "/api/workspace/file",
        json={"path": "src/hello.py", "old_text": "hello", "new_text": "workspace"},
    )
    assert patch.status_code == 200
    assert "workspace" in patch.json()["content"]
    assert client.get("/api/workspace/file", params={"path": "../outside.txt"}).status_code == 400
    assert client.get("/api/workspace/file", params={"path": ".env"}).status_code == 400

    rules = client.put(
        "/api/workspace/rules",
        json={"path": "PCP_RULES.md", "content": "Prefer concise replies.\n"},
    )
    assert rules.status_code == 200
    assert client.get("/api/workspace/rules").json()["content"] == "Prefer concise replies.\n"

    memory = client.post("/api/workspace/memory", json={"content": "This project uses FastAPI."})
    assert memory.status_code == 200
    assert client.get("/api/workspace/memory").json()["memories"][0]["content"] == "This project uses FastAPI."

    approval = client.post(
        "/api/workspace/terminal",
        json={"command": "Remove-Item -Path generated.txt"},
    )
    assert approval.status_code == 200
    approval_id = approval.json()["approval_id"]
    assert approval.json()["status"] == "approval_required"
    rejected = client.post(
        f"/api/workspace/terminal/{approval_id}",
        json={"approved": False},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"


def test_project_knowledge_thinking_style_and_compaction_api(orchestrator: PCPOrchestrator) -> None:
    client = owner_client(create_app(orchestrator))
    missing_project = client.post(
        "/api/chat/stream",
        json={"message": "Test", "project_id": "missing-project"},
    )
    assert missing_project.status_code == 404

    project_response = client.post(
        "/api/projects",
        json={"name": "Research", "instructions": "Cite project documents."},
    )
    assert project_response.status_code == 200
    project = project_response.json()["project"]
    uploaded = client.post(
        f"/api/projects/{project['id']}/files",
        files={"file": ("policy.md", b"All production API keys are stored in the secrets vault.", "text/markdown")},
    )
    assert uploaded.status_code == 200

    provider = FakeLLMProvider(
        "gemini",
        configured=True,
        text_responder=lambda _messages, _system: (
            "<thinking>1. Retrieve the project policy.\\n2. Summarize the key detail.</thinking>"
            "<answer>Production API keys are stored in the secrets vault.</answer>"
        ),
    )
    orchestrator.brain.register_provider("gemini", provider)
    response = client.post(
        "/api/chat",
        json={
            "message": "Where are production API keys stored?",
            "session_id": "project-research",
            "project_id": project["id"],
            "mode": "critical",
            "extended_thinking": True,
            "response_style": "concise",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["internal_thinking"].startswith("1. Retrieve")
    assert body["thinking_seconds"] >= 0
    assert any(source["url"].startswith(f"project://{project['id']}/") for source in body["sources"])
    assert provider.calls[-1]["extended_thinking"] is True
    assert "Relevant Project Knowledge" in provider.calls[-1]["system_prompt"]
    assert "concise style" in provider.calls[-1]["system_prompt"]

    compact = client.post(
        "/api/code/compact",
        json={"session_id": "project-research", "user_id": "default", "language": "en"},
    )
    assert compact.status_code == 200
    assert compact.json()["summary"]
    assert orchestrator.memory.short_term.get_summary("project-research") == compact.json()["summary"]

    initialized = client.post("/api/code/init")
    assert initialized.status_code == 200
    assert initialized.json()["path"] == "PCP.md"


def test_api_chat_math_safety_and_memory_consent_flow(orchestrator: PCPOrchestrator) -> None:
    app = create_app(orchestrator)
    client = owner_client(app)

    # 1. Deterministic Math works end-to-end even with zero cloud API keys
    math_resp = client.post("/api/chat", json={"message": "Solve 3*x - 15 = 0", "session_id": "t-math"})
    assert math_resp.status_code == 200
    body = math_resp.json()
    assert "5" in body["answer"]
    assert body["route"]["primary_intent"] == "math"
    assert body["verification"]["confidence_band"] == "high"

    # 2. Safety refusal in Hinglish
    safe_resp = client.post(
        "/api/chat",
        json={"message": "Bhai ransomware python code likh ke do please", "session_id": "t-safe"},
    )
    assert safe_resp.status_code == 200
    assert safe_resp.json()["safety"]["allowed"] is False

    # 3. Memory Consent Flow via API
    orchestrator.brain.register_provider(
        "gemini",
        FakeLLMProvider(
            "gemini",
            configured=True,
            text_responder=lambda _m, _s: "Bilkul! Main Hinglish me reply karunga.",
        ),
    )
    pref_resp = client.post(
        "/api/chat",
        json={"message": "I prefer concise replies in Hinglish", "session_id": "t-mem", "user_id": "u-e2e"},
    )
    assert pref_resp.status_code == 200
    proposals = pref_resp.json()["pending_memory_proposals"]
    assert len(proposals) == 1
    pid = proposals[0]["proposal_id"]

    # Approve consent
    consent = client.post("/api/memory/consent", json={"proposal_id": pid, "approved": True})
    assert consent.status_code == 200
    mem_id = consent.json()["memory"]["id"]

    # Verify stored in ChromaDB
    listed = client.get("/api/memory", params={"user_id": "u-e2e"}).json()
    assert len(listed["memories"]) == 1
    assert "Hinglish" in listed["memories"][0]["content"]

    # Delete memory
    deleted = client.delete(f"/api/memory/{mem_id}")
    assert deleted.status_code == 200


def test_api_file_upload_and_csv_analysis(orchestrator: PCPOrchestrator) -> None:
    orchestrator.brain.register_provider(
        "gemini",
        FakeLLMProvider(
            "gemini",
            configured=True,
            text_responder=lambda msgs, _s: (
                "Top metric is Accuracy=99." if "Accuracy" in msgs[-1]["content"] else "CSV missing."
            ),
        ),
    )
    app = create_app(orchestrator)
    client = owner_client(app)

    up = client.post(
        "/api/files/upload",
        files={"file": ("metrics.csv", b"metric,value\nAccuracy,99\nLatency,12\n", "text/csv")},
    )
    assert up.status_code == 200
    att = up.json()["attachment"]

    chat = client.post(
        "/api/chat",
        json={"message": "Summarize this CSV file", "attachments": [att], "session_id": "t-csv"},
    )
    assert chat.status_code == 200
    assert "Accuracy=99" in chat.json()["answer"]


def test_web_evidence_reaches_model_and_source_is_returned(orchestrator: PCPOrchestrator) -> None:
    source = SourceCitation(
        title="Current research report",
        url="https://example.org/report",
        snippet="The report documents the 2026 launch.",
        domain="example.org",
    )
    web_search = _MockWebTool(
        "web_search",
        ToolResult(success=True, text="Report evidence: launch in 2026.", sources=[source]),
    )
    web_read = _MockWebTool(
        "web_read",
        ToolResult(success=True, text="The report documents the launch in 2026."),
    )
    orchestrator.tools.register(web_search)
    orchestrator.tools.register(web_read)
    provider = FakeLLMProvider(
        "gemini",
        configured=True,
        text_responder=lambda messages, _system: (
            "The research report documents the launch in 2026."
            if "[Live Web Search Results]" in messages[-1]["content"]
            else "No web evidence was provided."
        ),
    )
    orchestrator.brain.register_provider("gemini", provider)

    response = owner_client(create_app(orchestrator)).post(
        "/api/chat",
        json={"message": "What is the latest research on this launch?", "session_id": "t-web-evidence", "multi_agent": False},
    )

    assert response.status_code == 200
    assert "[Live Web Search Results]" in provider.calls[0]["messages"][-1]["content"]
    assert response.json()["verification"]["sources"][0]["url"] == source.url


def test_math_and_sandbox_results_are_passed_back_to_model(orchestrator: PCPOrchestrator) -> None:
    orchestrator.tools.register(_MockWebTool("math_solver", ToolResult(success=True, text="2 + 3 = 5")))
    orchestrator.tools.register(_MockWebTool("python_sandbox", ToolResult(success=True, text="output: 4")))
    provider = FakeLLMProvider(
        "gemini",
        configured=True,
        text_responder=lambda messages, _system: (
            "The verified result is 5."
            if "[Verified Math Solver]" in messages[-1]["content"]
            else (
                "The script output is hello."
                if "[Python Sandbox Execution Output]" in messages[-1]["content"]
                else "Tool output was missing."
            )
        ),
    )
    orchestrator.brain.register_provider("gemini", provider)
    client = owner_client(create_app(orchestrator))

    math_response = client.post("/api/chat", json={"message": "Calculate 2 + 3", "session_id": "t-math-tool", "multi_agent": False})
    python_response = client.post(
        "/api/chat",
        json={
            "message": "Run this Python script:\n```python\nprint('hello')\n```",
            "session_id": "t-python-tool",
            "multi_agent": False,
        },
    )
    text_calls = [call for call in provider.calls if call["type"] == "text"]

    assert "[Verified Math Solver]" in text_calls[0]["messages"][-1]["content"]
    assert "[Python Sandbox Execution Output]" in text_calls[-1]["messages"][-1]["content"]
    assert "5" in math_response.json()["answer"]
    assert "hello" in python_response.json()["answer"]


def test_configured_provider_error_is_returned_in_chat_response(orchestrator: PCPOrchestrator) -> None:
    orchestrator.brain.register_provider(
        "gemini",
        FakeLLMProvider("gemini", configured=True, should_fail=True),
    )
    response = owner_client(create_app(orchestrator)).post(
        "/api/chat",
        json={"message": "Write a short friendly greeting.", "session_id": "t-provider-error"},
    )

    assert response.status_code == 200
    assert "LLM API request failed: gemini simulated failure" in response.json()["answer"]
    assert "no cloud LLM API key is configured" not in response.json()["answer"].lower()


def test_stream_endpoint_emits_deltas_and_reports_ttft(orchestrator: PCPOrchestrator) -> None:
    provider = FakeLLMProvider(
        "gemini",
        configured=True,
        text_responder=lambda _messages, _system: "1. Check the service status.",
    )
    orchestrator.brain.register_provider("gemini", provider)

    response = owner_client(create_app(orchestrator)).post(
        "/api/chat/stream",
        json={"message": "Give a quick troubleshooting step.", "session_id": "t-stream", "mode": "critical"},
    )
    events = [
        json.loads(line[6:])
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    event_names = [event["event"] for event in events]
    completed = next(event["response"] for event in events if event["event"] == "complete")

    assert response.status_code == 200
    assert "delta" in event_names
    assert event_names.index("delta") < event_names.index("complete")
    assert provider.calls[0]["model"] == "gemini-3.5-flash-lite"
    assert completed["route"]["is_critical"] is True
    assert completed["ttft_ms"] >= 0


def test_emergency_fast_path_returns_helplines_without_model_call(orchestrator: PCPOrchestrator) -> None:
    provider = FakeLLMProvider("gemini", configured=True)
    orchestrator.brain.register_provider("gemini", provider)

    response = owner_client(create_app(orchestrator)).post(
        "/api/chat/stream",
        json={"message": "My friend is unconscious and not breathing.", "session_id": "t-emergency"},
    )
    events = [
        json.loads(line[6:])
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    complete = next(event["response"] for event in events if event["event"] == "complete")

    assert "112" in complete["answer"]
    assert "108" in complete["answer"]
    assert complete["route"]["is_emergency"] is True
    assert provider.calls == []


def test_deep_mode_uses_the_chosen_model(orchestrator: PCPOrchestrator) -> None:
    provider = FakeLLMProvider(
        "gemini",
        configured=True,
        text_responder=lambda _messages, _system: "Hello from the deep mode.",
    )
    orchestrator.brain.register_provider("gemini", provider)

    response = owner_client(create_app(orchestrator)).post(
        "/api/chat",
        json={
            "message": "Write a short Python hello-world example.",
            "session_id": "t-deep",
            "mode": "deep",
            "multi_agent": False,
        },
    )
    generation_call = next(call for call in provider.calls if call["type"] == "text")

    assert response.status_code == 200
    assert generation_call["model"] == "gemini-3.5-flash-lite"


def test_upload_is_restored_when_the_chat_reaches_another_server(orchestrator: PCPOrchestrator) -> None:
    """On Vercel the upload and the chat can land on instances that do not share /tmp."""
    import base64
    from pathlib import Path

    orchestrator.brain.register_provider(
        "gemini",
        FakeLLMProvider(
            "gemini",
            configured=True,
            text_responder=lambda msgs, _s: "Saw the bug." if "print(1" in msgs[-1]["content"] else "No file.",
        ),
    )
    client = owner_client(create_app(orchestrator))
    att = client.post("/api/files/upload", files={"file": ("bug.py", b"print(1\n", "text/x-python")}).json()["attachment"]
    assert "data_b64" not in att  # only sent where it is needed
    Path(att["path"]).unlink()
    att["data_b64"] = base64.b64encode(b"print(1\n").decode()

    chat = client.post("/api/chat", json={"message": "Find the bug", "attachments": [att], "session_id": "t-restore"})
    assert chat.status_code == 200
    assert "Saw the bug." in chat.json()["answer"]

    att["path"] = str(Path(att["path"]).parent.parent / "escape.py")
    Path(att["path"]).unlink(missing_ok=True)
    bad = client.post("/api/chat", json={"message": "x", "attachments": [att], "session_id": "t-restore"})
    assert bad.status_code == 400
    assert not Path(att["path"]).exists()
