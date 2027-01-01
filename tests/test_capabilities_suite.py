"""Tests for browser_audit, parallel multi-agent/subagents, scheduler/cron, save_skill, github_inspect, and /api/capabilities."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from pcp.agents.base import PlanItem, SharedTaskState
from pcp.agents.coordinator import MultiAgentCoordinator
from pcp.api.server import create_app
from pcp.automation.scheduler import TaskScheduler, next_cron_run, parse_cron_expression
from pcp.brain.base import LLMResponse
from pcp.brain.manager import BrainManager
from pcp.core.access import Access, reset_access, set_access
from pcp.core.language import get_language_info
from pcp.core.orchestrator import PCPOrchestrator
from pcp.extensions.state import ExtensionState
from pcp.skills.manager import SkillManager
from pcp.tools.automation_tools import (
    DeleteScheduledTaskTool,
    ListScheduledTasksTool,
    SaveSkillTool,
    ScheduleTaskTool,
)
from pcp.tools.browser_tools import BrowserAuditTool, BrowserSessionManager
from pcp.tools.github_tools import GitHubInspectTool
from pcp.tools.registry import ToolRegistry
from pcp.tools.subagent_tools import SpawnSubagentsTool


def test_cron_parser_and_scheduler_lifecycle(tmp_path) -> None:
    parsed = parse_cron_expression("0 9 * * 1-5")
    assert parsed[0] == frozenset({0})
    assert parsed[1] == frozenset({9})

    for bad in ("0 9 ? * 1", "99 9 * * *", "0 9 * *"):
        try:
            parse_cron_expression(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected ValueError for cron '{bad}'")

    base = datetime(2027, 1, 1, 8, 30, tzinfo=timezone.utc)  # Friday
    nxt = next_cron_run("0 9 * * 1-5", after=base)
    assert nxt == datetime(2027, 1, 1, 9, 0, tzinfo=timezone.utc)

    sched = TaskScheduler(tmp_path / "sched.db")
    job = sched.create(
        title="Morning check",
        prompt="Summarize repo status",
        schedule_type="cron",
        cron_expression="0 9 * * *",
    )
    assert job["state"] == "active"
    assert len(sched.list()) == 1

    paused = sched.set_state(job["id"], "paused")
    assert paused["state"] == "paused"

    one_off = sched.create(
        title="Past reminder",
        prompt="Send report",
        schedule_type="one_off",
        fire_time="2026-01-01T00:00:00Z",
    )
    due = sched.get_due(now=datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc))
    assert [t["id"] for t in due] == [one_off["id"]]
    done = sched.mark_ran(one_off["id"])
    assert done is not None and done["state"] == "completed"
    assert sched.delete(job["id"]) is True


async def test_automation_tools_and_custom_skill_creation(isolated_config, tmp_path) -> None:
    sched = TaskScheduler(tmp_path / "tools.db")
    res = await ScheduleTaskTool(sched).execute(
        title="Audit site",
        prompt="Run browser_audit on https://example.com",
        schedule_type="cron",
        cron_expression="*/30 * * * *",
    )
    assert res.success and res.data["id"].startswith("job-")

    listed = await ListScheduledTasksTool(sched).execute()
    assert listed.success and "Audit site" in listed.text

    deleted = await DeleteScheduledTaskTool(sched).execute(task_id=res.data["id"])
    assert deleted.success

    skills = SkillManager(isolated_config, ExtensionState(isolated_config.root_dir / "data" / "ext.json"))
    save_tool = SaveSkillTool(skills)
    bad_skill = await save_tool.execute(name="../escape", description="bad", instructions="nope")
    assert not bad_skill.success

    ok_skill = await save_tool.execute(
        name="release-check",
        description="Verify release readiness before tagging.",
        instructions="1. Run pytest\n2. Check git status",
        category="engineering",
        keywords="release check, tag readiness",
    )
    assert ok_skill.success
    assert skills.get("release-check") is not None


async def test_browser_audit_tool_formats_score_and_issues(isolated_config) -> None:
    manager = BrowserSessionManager(isolated_config)
    manager.audit = AsyncMock(
        return_value={
            "url": "https://example.com",
            "title": "Example",
            "score": 83,
            "issues": ["1 image(s) missing alt text"],
            "warnings": ["Missing lang attribute on <html>"],
            "metrics": {"ttfb_ms": 45, "load_ms": 320, "images_missing_alt": 1},
            "console_errors": [],
            "network_errors": [],
        }
    )
    res = await BrowserAuditTool(manager).execute()
    assert res.success
    assert "83/100" in res.text
    assert "missing alt text" in res.text
    assert "ttfb_ms: 45" in res.text


async def test_spawn_subagents_runs_in_parallel() -> None:
    active = 0
    peak = 0

    class _ParallelBrain:
        def has_configured_provider(self) -> bool:
            return True

        async def generate(self, *, messages, system_prompt, role=None, **_kwargs):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.05)
            active -= 1
            return LLMResponse(content=f"Done({role}): {messages[0]['content']}", provider="fake", model="m1")

    tool = SpawnSubagentsTool(_ParallelBrain())  # type: ignore[arg-type]
    res = await tool.execute(
        tasks=[
            {"role": "Security", "prompt": "Check auth", "model_role": "critic"},
            {"role": "Perf", "prompt": "Check LCP", "model_role": "researcher"},
            {"role": "Docs", "prompt": "Check README", "model_role": "researcher"},
        ]
    )
    assert res.success
    assert res.data["succeeded"] == 3
    assert peak >= 2  # actually ran concurrently


async def test_coordinator_runs_multiple_research_steps_concurrently(isolated_config) -> None:
    active = 0
    peak = 0

    class _ConcurrentResearcher:
        async def execute_step(self, state: SharedTaskState, step: PlanItem) -> str:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.05)
            active -= 1
            step.done = True
            step.status = "completed"
            state.research_notes.append(f"Note {step.step_id}")
            return "ok"

    class _FakePlanner:
        async def plan(self, state: SharedTaskState, max_steps: int = 6):
            items = [
                PlanItem(step_id=1, assigned_agent="Researcher", task="Check A"),
                PlanItem(step_id=2, assigned_agent="Researcher", task="Check B"),
            ]
            state.plan_items = items
            return items

    coord = MultiAgentCoordinator(isolated_config, brain=None, tools=ToolRegistry())
    coord.planner = _FakePlanner()  # type: ignore[assignment]
    coord.researcher = _ConcurrentResearcher()  # type: ignore[assignment]
    state = await coord.run("Compare A and B", language=get_language_info("en"))
    assert len(state.research_notes) == 2
    assert peak == 2


async def test_github_inspect_validates_repo_and_blocks_guests(isolated_config) -> None:
    tool = GitHubInspectTool()
    bad = await tool.execute(action="prs", repo="not-a-valid;repo")
    assert not bad.success and "owner/repo" in bad.error

    reg = ToolRegistry()
    reg.register(tool)
    token = set_access(Access(owner=False, guest_id="visitor-1", local=False))
    try:
        denied, _ = await reg.invoke("github_inspect", action="prs", repo="octocat/Hello-World")
        assert not denied.success and "owner" in denied.error.lower()
    finally:
        reset_access(token)


def test_capabilities_and_schedules_api_endpoints(isolated_config, monkeypatch) -> None:
    token = "test-owner-token-1234567890"
    monkeypatch.setenv("PCP_ACCESS_TOKEN", token)
    orch = PCPOrchestrator(config=isolated_config)
    app = create_app(orch)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    owner_headers = {"Authorization": f"Bearer {token}"}

    cap_res = client.get("/api/capabilities")
    assert cap_res.status_code == 200
    payload = cap_res.json()
    assert len(payload["pillars"]) == 8
    assert payload["total_tools"] >= 20

    # Guests cannot mutate schedules
    denied = client.post(
        "/api/schedules",
        json={"title": "Nope", "prompt": "Nope", "schedule_type": "cron", "cron_expression": "0 9 * * *"},
    )
    assert denied.status_code in {401, 403}

    create_res = client.post(
        "/api/schedules",
        headers=owner_headers,
        json={
            "title": "Daily check",
            "prompt": "Review open PRs",
            "schedule_type": "cron",
            "cron_expression": "0 9 * * 1-5",
        },
    )
    assert create_res.status_code == 200
    task_id = create_res.json()["task"]["id"]

    list_res = client.get("/api/schedules", headers=owner_headers)
    assert list_res.status_code == 200
    assert any(t["id"] == task_id for t in list_res.json()["tasks"])

    pause_res = client.post(f"/api/schedules/{task_id}/state", headers=owner_headers, json={"state": "paused"})
    assert pause_res.status_code == 200 and pause_res.json()["task"]["state"] == "paused"

    del_res = client.delete(f"/api/schedules/{task_id}", headers=owner_headers)
    assert del_res.status_code == 200 and del_res.json()["deleted"] is True

    skill_res = client.post(
        "/api/skills/create",
        headers=owner_headers,
        json={
            "name": "smoke-test",
            "description": "Quick smoke verification workflow.",
            "instructions": "Run health endpoint check.",
            "category": "qa",
        },
    )
    assert skill_res.status_code == 200 and skill_res.json()["skill"]["name"] == "smoke-test"
