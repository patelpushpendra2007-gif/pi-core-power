"""Tests for live browser tools, SSRF guards, access control, routing, browser mode, and simplified UI."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from pcp.agents.base import PlanItem, SharedTaskState
from pcp.agents.code_agent import CodeAgent
from pcp.agents.researcher import ResearcherAgent
from pcp.brain.manager import BrainManager
from pcp.core.access import Access, reset_access, set_access
from pcp.core.types import RouteIntent, SourceCitation
from pcp.router.classifier import IntentRouter
from pcp.tools.base import BaseTool, ToolResult
from pcp.tools.browser_tools import (
    BrowserCloseTool,
    BrowserInteractTool,
    BrowserOpenTool,
    BrowserScreenshotTool,
    BrowserSessionManager,
    _sanitize_url,
    is_browser_url_allowed,
)
from pcp.tools.registry import ToolRegistry, build_default_registry


class _SlowBrowserTool(BaseTool):
    name = "browser_open"
    category = "browser"

    async def execute(self, **_kwargs) -> ToolResult:
        await asyncio.sleep(0.1)
        return ToolResult(success=True, text="late")


def test_browser_url_guard_and_sanitizer() -> None:
    assert not is_browser_url_allowed("file:///etc/passwd")[0]
    assert not is_browser_url_allowed("http://169.254.169.254/latest/meta-data/")[0]
    assert not is_browser_url_allowed("http://10.0.0.5/internal")[0]
    assert not is_browser_url_allowed("http://localhost:8000", allow_local_dev=False)[0]
    assert not is_browser_url_allowed("http://127.0.0.1:3000", allow_local_dev=False)[0]
    assert is_browser_url_allowed("http://localhost:8000", allow_local_dev=True)[0]
    assert is_browser_url_allowed("http://127.0.0.1:3000/app", allow_local_dev=True)[0]
    assert is_browser_url_allowed("https://example.com")[0]

    assert _sanitize_url("https://example.com/api?token=secret123#frag") == "https://example.com/api"


async def test_browser_tools_are_owner_only_and_hidden_on_vercel(isolated_config, monkeypatch) -> None:
    brain = BrainManager(isolated_config)
    registry = build_default_registry(isolated_config, brain)
    for name in ("browser_open", "browser_interact", "browser_screenshot", "browser_close"):
        assert name in registry.tool_names()

    guest_token = set_access(Access(owner=False, guest_id="guest-1", local=False))
    try:
        res, trace = await registry.invoke("browser_open", url="https://example.com")
        assert res.success is False
        assert "owner" in res.error.lower()
        assert trace.success is False
        assert "browser_open" not in {t["name"] for t in registry.available_tools()}
    finally:
        reset_access(guest_token)

    monkeypatch.setenv("VERCEL", "1")
    vercel_names = set(build_default_registry(isolated_config, brain).tool_names())
    assert "browser_open" not in vercel_names
    assert "browser_interact" not in vercel_names


async def test_registry_uses_config_driven_browser_timeout() -> None:
    registry = ToolRegistry(external_timeout_seconds=0.05, browser_timeout_seconds=0.01)
    registry.register(_SlowBrowserTool())
    res, trace = await registry.invoke("browser_open", url="https://example.com")
    assert res.success is False
    assert "timed out" in res.error.lower()
    assert trace.success is False


async def test_browser_tool_wrappers_format_snapshot_and_screenshot(isolated_config, tmp_path) -> None:
    manager = BrowserSessionManager(isolated_config)
    sample_snapshot = {
        "url": "https://example.com/dashboard",
        "title": "Dashboard",
        "status": 200,
        "text": "Welcome back",
        "elements": [{"index": 1, "tag": "button", "type": "button", "role": "", "text": "Save", "href": "", "selector": "#save"}],
        "console_events": [{"type": "error", "text": "TypeError: boom"}],
        "network_errors": [{"method": "GET", "status": 500, "resource_type": "fetch", "url": "https://example.com/api"}],
    }
    manager.open_url = AsyncMock(return_value=sample_snapshot)
    manager.interact = AsyncMock(return_value=sample_snapshot)
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"\x89PNG\r\n\x1a\n")
    manager.screenshot = AsyncMock(return_value=shot)
    manager.close = AsyncMock(return_value=None)

    open_res = await BrowserOpenTool(manager).execute(url="https://example.com/dashboard")
    assert open_res.success
    assert "Title: Dashboard" in open_res.text
    assert "HTTP Status: 200" in open_res.text
    assert "TypeError: boom" in open_res.text
    assert "500" in open_res.text
    assert "#save" in open_res.text
    assert open_res.sources and open_res.sources[0].url == "https://example.com/dashboard"

    act_res = await BrowserInteractTool(manager).execute(action="click", selector="#save")
    assert act_res.success and "Welcome back" in act_res.text

    shot_res = await BrowserScreenshotTool(manager).execute(full_page=True)
    assert shot_res.success and shot_res.artifacts == [str(shot)]

    close_res = await BrowserCloseTool(manager).execute()
    assert close_res.success
    manager.close.assert_awaited_once()


async def test_router_detects_urls_and_hinglish_browser_queries() -> None:
    router = IntentRouter()
    for query in (
        "Check https://example.com and tell me what errors appear",
        "browser me jaake dekho kya chal raha hai",
        "inspect console error on localhost:3000",
        "Take a screenshot of this webpage",
    ):
        decision = await router.route(query)
        assert decision.primary_intent == RouteIntent.RESEARCH, query
        assert "browser_open" in decision.recommended_tools, query


async def test_researcher_reads_explicit_url_and_falls_back_to_browser() -> None:
    class _EmptyReadTool(BaseTool):
        name = "web_read"
        category = "web"

        async def execute(self, url: str = "", **_kwargs) -> ToolResult:
            return ToolResult(success=True, text="Loading...")

    class _FakeBrowserOpenTool(BaseTool):
        name = "browser_open"
        category = "browser"

        async def execute(self, url: str = "", **_kwargs) -> ToolResult:
            return ToolResult(
                success=True,
                text=f"Title: Rendered App\nURL: {url}\n\nLoaded JS dashboard content.",
                sources=[SourceCitation(title="Rendered App", url=url, snippet="Loaded JS", domain="example.com")],
            )

    registry = ToolRegistry()
    registry.register(_EmptyReadTool())
    registry.register(_FakeBrowserOpenTool())
    researcher = ResearcherAgent(brain=None, tools=registry)
    state = SharedTaskState(user_query="Check https://example.com/app", language=SimpleNamespace(code="en"))
    step = PlanItem(step_id=1, assigned_agent="Researcher", task="Inspect URL")

    out = await researcher.execute_step(state, step)
    assert step.done is True
    assert "Loaded JS dashboard content" in out
    assert state.sources and state.sources[0].url == "https://example.com/app"


async def test_code_agent_browser_mode_tracks_sources_and_auto_closes() -> None:
    closed = []
    prompts = []

    class _FakeOpen(BaseTool):
        name = "browser_open"
        category = "browser"

        async def execute(self, url: str = "", **_kwargs) -> ToolResult:
            return ToolResult(
                success=True,
                text="Title: Demo\nURL: https://example.com\n\nHello browser",
                sources=[SourceCitation(title="Demo", url="https://example.com", snippet="Hello browser", domain="example.com")],
            )

    class _FakeClose(BaseTool):
        name = "browser_close"
        category = "browser"

        async def execute(self, **_kwargs) -> ToolResult:
            closed.append(True)
            return ToolResult(success=True, text="closed")

    class _FakeBrain:
        agent_model_name = "test-model"

        def has_active_provider(self) -> bool:
            return True

        async def generate_json(self, *, messages, system_prompt, **_kwargs):
            prompts.append(system_prompt)
            if len(prompts) == 1:
                return {"note": "Open target URL", "calls": [{"tool": "browser_open", "arguments": {"url": "https://example.com"}}], "done": False, "answer": ""}
            return {"note": "Done", "calls": [], "done": True, "answer": "Saw Demo page."}

    registry = ToolRegistry()
    registry.register(_FakeOpen())
    registry.register(_FakeClose())
    agent = CodeAgent(_FakeBrain(), registry)  # type: ignore[arg-type]

    result = await agent.run("Open https://example.com", mode="browser")
    assert result.answer == "Saw Demo page."
    assert result.sources and result.sources[0].url == "https://example.com"
    assert result.steps[0].agent_name == "Browser agent"
    assert "OBSERVE FIRST" in prompts[0]
    assert closed == [True]


def test_simplified_ui_has_no_3d_background_or_threejs() -> None:
    root = Path(__file__).resolve().parents[1]
    index_html = (root / "web" / "index.html").read_text(encoding="utf-8")
    public_html = (root / "public" / "index.html").read_text(encoding="utf-8")
    app_js = (root / "web" / "app.js").read_text(encoding="utf-8")

    assert index_html == public_html
    assert 'value="browser"' in index_html
    for removed in ("spatial-backdrop", "bgCanvas", "bg-video", "coreCanvas", "fxModeBtn", "sceneMenu", "hudThemeSelect"):
        assert removed not in index_html, f"Found leftover 3D element: {removed}"
    assert "three.module.js" not in app_js
    assert "loadThreeBackground" not in app_js
    assert "loadThreeCore" not in app_js
    assert "bindTiltCards" not in app_js
