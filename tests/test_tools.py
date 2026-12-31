"""Tests for all 7 plugin Tool categories, SSRF guards, sandbox isolation, and plugin discovery."""

from __future__ import annotations

import asyncio

from pcp.brain.manager import BrainManager
from pcp.tools.base import BaseTool, ToolResult
from pcp.tools.registry import ToolRegistry, build_default_registry
from pcp.tools.web_tools import is_safe_public_url
from pcp.workspace.commands import CommandExecutor
from pcp.workspace.service import WorkspaceService


class _CountingSearchTool(BaseTool):
    name = "web_search"
    category = "web"

    def __init__(self) -> None:
        self.calls = 0

    async def execute(self, query: str = "", **_kwargs) -> ToolResult:
        self.calls += 1
        return ToolResult(success=True, text=f"Results for {query}")


class _SlowExternalTool(BaseTool):
    name = "slow_api"
    category = "api"

    async def execute(self, **_kwargs) -> ToolResult:
        await asyncio.sleep(0.1)
        return ToolResult(success=True, text="late")


async def test_external_search_results_are_cached() -> None:
    registry = ToolRegistry()
    search = _CountingSearchTool()
    registry.register(search)

    first, _ = await registry.invoke("web_search", query="latest results")
    second, trace = await registry.invoke("web_search", query="latest results")

    assert first.text == second.text
    assert search.calls == 1
    assert trace.duration_ms == 0


async def test_external_tool_timeout_returns_quick_failure(monkeypatch) -> None:
    monkeypatch.setattr("pcp.tools.registry._EXTERNAL_TOOL_TIMEOUT_SECONDS", 0.01)
    registry = ToolRegistry()
    registry.register(_SlowExternalTool())

    result, trace = await registry.invoke("slow_api")

    assert result.success is False
    assert "timed out" in result.error
    assert trace.success is False


def test_workspace_file_tools_confine_paths_and_return_unified_diffs(isolated_config) -> None:
    workspace = WorkspaceService(isolated_config)
    created = workspace.write_file("src/sample.py", "print('before')\n")
    assert created["diff"].startswith("--- /dev/null\n+++ b/src/sample.py")

    updated = workspace.patch_file("src/sample.py", "before", "after")
    assert "@@ " in updated["diff"]
    assert workspace.read_file("src/sample.py")["content"] == "print('after')\n"

    large_content = "before\n" + ("x" * 250_000)
    workspace.write_file("src/large.txt", large_content)
    workspace.patch_file("src/large.txt", "before", "after")
    patched_large_content = workspace.read_file("src/large.txt", max_chars=300_000)["content"]
    assert len(patched_large_content) == len(large_content) - 1
    assert patched_large_content.endswith("x" * 250_000)

    (isolated_config.root_dir / ".env").write_text("PRIVATE_VALUE=hidden", encoding="utf-8")
    listed = workspace.list_files()
    assert ".env" not in {entry["name"] for entry in listed}
    assert all(".env" not in item["path"] for item in workspace.search_code("PRIVATE_VALUE"))

    for protected_path in (".env", ".env.local", "../outside.txt"):
        try:
            workspace.read_file(protected_path)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected workspace access denial for {protected_path}")


async def test_terminal_requires_approval_and_strips_secrets(monkeypatch, isolated_config) -> None:
    workspace = WorkspaceService(isolated_config)
    executor = CommandExecutor(workspace)
    assert executor._is_read_only("Get-Location")
    assert executor._is_read_only("Get-Content -Path README.md")
    assert not executor._is_read_only("Get-Content -Path .env")
    assert not executor._is_read_only("Get-ChildItem -Path ..")

    monkeypatch.setenv("GEMINI_API_KEY", "do-not-inherit")
    executions = []

    class _Process:
        returncode = 0

        async def communicate(self):
            return b"approved output", None

        def kill(self):
            raise AssertionError("This test command should not time out.")

    async def fake_create_subprocess_exec(*args, **kwargs):
        executions.append((args, kwargs))
        return _Process()

    monkeypatch.setattr("pcp.workspace.commands.asyncio.create_subprocess_exec", fake_create_subprocess_exec)
    pending = await executor.execute("New-Item -Path output.txt")
    assert pending["status"] == "approval_required"
    assert executions == []

    rejected = await executor.decide(pending["approval_id"], approved=False)
    assert rejected["status"] == "rejected"
    assert executions == []

    pending_again = await executor.execute("New-Item -Path output.txt")
    approved = await executor.decide(pending_again["approval_id"], approved=True)
    assert approved["status"] == "completed"
    assert approved["output"] == "approved output"
    assert "GEMINI_API_KEY" not in executions[0][1]["env"]

    approval_events = []

    async def record_approval(event):
        approval_events.append(event)

    callback_token = executor.set_approval_event_callback(record_approval)
    try:
        waiting_command = asyncio.create_task(executor.execute("New-Item -Path agent-output.txt"))
        await asyncio.sleep(0)
        assert len(approval_events) == 1
        assert approval_events[0]["event"] == "terminal_approval"
        assert not waiting_command.done()

        agent_approval = approval_events[0]["approval"]
        await executor.decide(agent_approval["approval_id"], approved=True)
        assert (await waiting_command)["status"] == "completed"
    finally:
        executor.reset_approval_event_callback(callback_token)

    async def approve_immediately(event):
        await executor.decide(event["approval"]["approval_id"], approved=False)

    callback_token = executor.set_approval_event_callback(approve_immediately)
    try:
        assert (await executor.execute("New-Item -Path rejected-by-agent.txt"))["status"] == "rejected"
    finally:
        executor.reset_approval_event_callback(callback_token)

async def test_plugin_discovery_and_builtin_tools_registered(isolated_config) -> None:
    brain = BrainManager(isolated_config)
    registry = build_default_registry(isolated_config, brain)
    names = set(registry.tool_names())
    expected = {
        "web_search", "web_read", "python_sandbox", "file_reader", "file_writer",
        "math_solver", "image_understand", "image_generate", "voice_stt", "voice_tts",
        "api_connector", "world_clock",  # world_clock loaded dynamically from plugins/example_plugin.py
    }
    assert expected.issubset(names)

    clock_res, _ = await registry.invoke("world_clock")
    assert clock_res.success and "UTC:" in clock_res.text


async def test_python_sandbox_execution_artifacts_and_secret_isolation(isolated_config, monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-value-123")
    registry = build_default_registry(isolated_config, BrainManager(isolated_config))

    code = (
        "import os\n"
        "print('sum=', sum(range(1, 6)))\n"
        "print('key_present=', 'GEMINI_API_KEY' in os.environ)\n"
        "with open('result.txt', 'w') as f:\n"
        "    f.write('artifact ok')\n"
    )
    res, trace = await registry.invoke("python_sandbox", code=code)
    assert res.success is True
    assert "sum= 15" in res.text
    assert "key_present= False" in res.text
    assert len(res.artifacts) == 1
    assert trace.artifacts == res.artifacts

    # Timeout test
    timeout_res, _ = await registry.invoke("python_sandbox", code="while True:\n    pass", timeout_seconds=1)
    assert timeout_res.success is False
    assert "timed out" in timeout_res.error.lower()

    # AST security block test
    blocked_res, _ = await registry.invoke("python_sandbox", code="import subprocess\nprint(1)")
    assert blocked_res.success is False
    assert "blocked" in blocked_res.error.lower()


async def test_math_solver_all_modes(isolated_config) -> None:
    registry = build_default_registry(isolated_config, BrainManager(isolated_config))

    r1, _ = await registry.invoke("math_solver", mode="evaluate", expression="(12 + 8) * 5")
    assert r1.success and r1.data["numeric"] == 100.0

    r2, _ = await registry.invoke("math_solver", mode="solve", expression="2*x + 5 = 17")
    assert r2.success and "6" in r2.data["solutions"]

    r3, _ = await registry.invoke("math_solver", mode="differentiate", expression="x**3 + 2*x")
    assert r3.success and "3*x**2 + 2" in r3.data["result"]

    r4, _ = await registry.invoke("math_solver", mode="statistics", values=[10, 20, 30, 40])
    assert r4.success and r4.data["mean"] == 25.0

    r5, _ = await registry.invoke("math_solver", mode="convert_units", value=100, from_unit="C", to_unit="F")
    assert r5.success and abs(r5.data["result"] - 212.0) < 1e-6


async def test_file_reader_writer_pdf_docx_xlsx_csv_image(isolated_config) -> None:
    registry = build_default_registry(isolated_config, BrainManager(isolated_config))

    # PDF write + read
    w_pdf, _ = await registry.invoke("file_writer", path="report.pdf", title="PCP 6.1 Report", content="Accuracy first AI verification.")
    assert w_pdf.success
    r_pdf, _ = await registry.invoke("file_reader", path=w_pdf.data["path"])
    assert r_pdf.success and "Accuracy first" in r_pdf.text

    # DOCX write + read
    w_doc, _ = await registry.invoke("file_writer", path="notes.docx", title="Design Doc", content="- Bullet one\n- Bullet two")
    assert w_doc.success
    r_doc, _ = await registry.invoke("file_reader", path=w_doc.data["path"])
    assert r_doc.success and "Bullet one" in r_doc.text

    # XLSX write + read
    w_xls, _ = await registry.invoke(
        "file_writer",
        path="metrics.xlsx",
        rows=[{"module": "Router", "score": 98}, {"module": "Verifier", "score": 96}],
    )
    assert w_xls.success
    r_xls, _ = await registry.invoke("file_reader", path=w_xls.data["path"])
    assert r_xls.success and "Verifier" in r_xls.text

    # CSV write + read
    w_csv, _ = await registry.invoke("file_writer", path="data.csv", rows=[["city", "temp"], ["Pune", 29]])
    assert w_csv.success
    r_csv, _ = await registry.invoke("file_reader", path=w_csv.data["path"])
    assert r_csv.success and "Pune" in r_csv.text

    # PNG Image write + read
    w_img, _ = await registry.invoke("file_writer", path="sample.png", width=128, height=64)
    assert w_img.success
    r_img, _ = await registry.invoke("file_reader", path=w_img.data["path"])
    assert r_img.success and r_img.data["width"] == 128 and r_img.data["height"] == 64

    # Path containment test
    denied, _ = await registry.invoke("file_reader", path="C:/Windows/System32/drivers/etc/hosts")
    assert not denied.success and "denied" in denied.error.lower()


def test_ssrf_url_guard_blocks_internal_targets() -> None:
    assert not is_safe_public_url("http://127.0.0.1:8000/api/health")[0]
    assert not is_safe_public_url("http://localhost/admin")[0]
    assert not is_safe_public_url("http://169.254.169.254/latest/meta-data/")[0]
    assert not is_safe_public_url("http://10.0.0.5/secret")[0]
    assert not is_safe_public_url("file:///etc/passwd")[0]
    assert is_safe_public_url("https://example.com")[0]


def test_attachment_tools_exist_on_vercel_and_images_work_without_pillow(
    isolated_config, monkeypatch, tmp_path
) -> None:
    import asyncio
    import sys

    from pcp.brain.manager import BrainManager
    from pcp.tools.image_tools import ImageUnderstandTool
    from pcp.tools.registry import build_default_registry

    monkeypatch.setenv("VERCEL", "1")
    brain = BrainManager(isolated_config)
    names = build_default_registry(isolated_config, brain).tool_names()
    assert "file_reader" in names and "image_understand" in names
    monkeypatch.delenv("VERCEL")

    monkeypatch.setitem(sys.modules, "PIL", None)  # as on Vercel, where Pillow is not installed
    png = tmp_path / "shot.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 32)
    res = asyncio.run(ImageUnderstandTool(isolated_config, brain).execute(path=str(png)))
    assert res.success and res.data["metadata"]["format"] == "PNG"

    junk = tmp_path / "junk.png"
    junk.write_bytes(b"not an image")
    assert not asyncio.run(ImageUnderstandTool(isolated_config, brain).execute(path=str(junk))).success
