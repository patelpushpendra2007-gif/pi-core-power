"""Tests for Multi-Agent Mode (Planner -> Researcher -> Coder -> Critic)."""

from __future__ import annotations

from pcp.agents.base import PlanItem, SharedTaskState
from pcp.agents.coordinator import MultiAgentCoordinator
from pcp.agents.coder import CoderAgent
from pcp.agents.planner import PlannerAgent
from pcp.agents.researcher import ResearcherAgent
from pcp.brain.manager import BrainManager
from pcp.core.language import get_language_info
from pcp.core.types import SourceCitation
from pcp.tools.base import BaseTool, ToolResult
from pcp.tools.registry import build_default_registry
from tests.conftest import FakeLLMProvider
from pcp.workspace.commands import CommandExecutor
from pcp.workspace.service import WorkspaceService


class _StubSearch(BaseTool):
    name = "web_search"
    category = "web"
    description = "stub search"

    async def execute(self, **kwargs) -> ToolResult:
        return ToolResult(
            success=True,
            text="[1] Python Docs (https://python.org)",
            sources=[SourceCitation(title="Python Docs", url="https://python.org", snippet="Official Python site", domain="python.org")],
        )


async def test_multi_agent_collaboration_and_sandbox_verification(isolated_config) -> None:
    brain = BrainManager(isolated_config)

    def json_responder(messages, system_prompt):
        sp = system_prompt.lower()
        if "planner agent" in sp:
            return {
                "steps": [
                    {"assigned_agent": "Researcher", "task": "Verify formula context"},
                    {"assigned_agent": "Coder", "task": "Compute squares 1..5 in Python"},
                ]
            }
        if "research" in sp or "web search query" in sp:
            return {"query": "sum of squares 1 to 5"}
        if "coder agent" in sp:
            return {"code": "vals = [i*i for i in range(1, 6)]\nprint('squares_sum=', sum(vals))"}
        if "silent final-quality critic" in sp:
            return {
                "approved": True,
                "feedback": "Verified sandbox result squares_sum=55 matches formula.",
                "improved_answer": "The sum of squares from 1 to 5 is 55.",
            }
        return {}

    brain.register_provider(
        "gemini",
        FakeLLMProvider(
            "gemini",
            configured=True,
            text_responder=lambda _m, _s: "The sum of squares from 1 to 5 is 55 (verified in Python sandbox).",
            json_responder=json_responder,
        ),
    )

    registry = build_default_registry(isolated_config, brain)
    registry.register(_StubSearch())
    coordinator = MultiAgentCoordinator(isolated_config, brain, registry)

    progress_events = []
    streamed_tokens = []

    async def record_progress(event):
        progress_events.append(event)

    async def record_token(token):
        streamed_tokens.append(token)

    state = await coordinator.run(
        user_query="Research and compute the sum of squares from 1 to 5 using Python",
        language=get_language_info("en"),
        on_token=record_token,
        on_progress=record_progress,
    )

    agent_names = [step.agent_name for step in state.agent_steps]
    assert "Planner" in agent_names
    assert "Researcher" in agent_names
    assert "Coder" in agent_names
    assert "Critic" in agent_names
    assert state.draft_answer == "The sum of squares from 1 to 5 is 55."
    assert streamed_tokens == [state.draft_answer]
    assert any(t.tool_name == "python_sandbox" and t.success and "55" in t.output_preview for t in state.tool_traces)
    assert progress_events[0]["event"] == "plan"
    assert all(task.status == "completed" for task in state.plan_items)
    assert any(event["event"] == "verification" for event in progress_events)
    assert all("feedback" not in event for event in progress_events if event["event"] == "verification")


async def test_general_advice_does_not_trigger_research_tools(isolated_config) -> None:
    state = SharedTaskState(
        user_query="What is a practical way to stay organized?",
        language=get_language_info("en"),
    )
    assert PlannerAgent._heuristic_plan(state) == []

    registry = build_default_registry(isolated_config, None)
    researcher = ResearcherAgent(None, registry)
    step = PlanItem(step_id=1, assigned_agent="Researcher", task="Optional research")

    await researcher.execute_step(state, step)

    assert step.done is True
    assert state.tool_traces == []
    assert not any("[Web Search" in note for note in state.research_notes)


async def test_multi_agent_retries_failed_step_and_coder_returns_workspace_diff(isolated_config) -> None:
    config = isolated_config
    workspace = WorkspaceService(config)
    brain = BrainManager(config)
    brain.register_provider(
        "gemini",
        FakeLLMProvider(
            "gemini",
            configured=True,
            text_responder=lambda _m, _s: "",
            json_responder=lambda _m, _s: {"path": "src/agent.py", "content": "print('agent edit')\n"},
        ),
    )
    registry = build_default_registry(
        config,
        brain,
        workspace=workspace,
        command_executor=CommandExecutor(workspace),
    )
    coder = CoderAgent(brain, registry)
    state = SharedTaskState(
        user_query="Please edit the project file with the requested implementation",
        language=get_language_info("en"),
        workspace_rules="Keep edits focused.",
    )
    step = PlanItem(step_id=1, assigned_agent="Coder", task="Implement the requested file change")
    output = await coder.execute_step(state, step)

    assert step.status == "completed"
    assert "src/agent.py" in output
    assert "+++ b/src/agent.py" in state.workspace_changes[0].diff
    assert (workspace.root / "src" / "agent.py").read_text(encoding="utf-8") == "print('agent edit')\n"

    coordinator = MultiAgentCoordinator(config, None, registry)
    retry_calls = 0

    async def flaky_research(_state, retry_step):
        nonlocal retry_calls
        retry_calls += 1
        if retry_calls == 1:
            retry_step.done = False
            retry_step.error = "Temporary search failure"
            return "temporary failure"
        retry_step.done = True
        retry_step.error = ""
        retry_step.status = "completed"
        _state.research_notes.append("Recovered verified research evidence.")
        return "Recovered verified research evidence."

    coordinator.researcher.execute_step = flaky_research
    progress_events = []

    async def record_progress(event):
        progress_events.append(event)

    retry_state = await coordinator.run(
        user_query="Research this implementation detail",
        language=get_language_info("en"),
        on_progress=record_progress,
    )
    assert retry_calls == 2
    statuses = [
        (event["task"]["status"], event["task"]["attempts"])
        for event in progress_events
        if event["event"] == "task_update"
    ]
    assert ("failed", 1) in statuses
    assert ("running", 2) in statuses
    assert retry_state.plan_items[0].status == "completed"
