"""Coder Agent — writes, executes, and verifies Python code & file artifacts in sandbox."""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

from pcp.agents.base import PlanItem, SharedTaskState
from pcp.core.types import AgentStep, WorkspaceChange

if TYPE_CHECKING:
    from pcp.brain.manager import BrainManager
    from pcp.tools.registry import ToolRegistry


class CoderAgent:
    """Produces executable Python solutions and verifies them in the isolated sandbox."""

    def __init__(self, brain: BrainManager | None, tools: ToolRegistry) -> None:
        self.brain = brain
        self.tools = tools

    async def execute_step(self, state: SharedTaskState, step: PlanItem) -> str:
        start = time.perf_counter()
        output_summary = ""
        completed = False

        if _is_workspace_edit(state.user_query):
            output_summary, completed = await self._write_workspace_change(state, step)
            state.code_outputs.append(output_summary)
            step.done = completed
            step.status = "completed" if completed else "failed"
            step.error = "" if completed else output_summary[:500]
            state.agent_steps.append(
                AgentStep(
                    agent_name="Coder",
                    action=step.task,
                    output=output_summary[:600],
                    status="completed" if completed else "failed",
                    duration_ms=int((time.perf_counter() - start) * 1000),
                )
            )
            return output_summary

        # Check if user directly passed a Python code block
        code_block = _extract_python_block(state.user_query)

        if not code_block and self.brain is not None and self.brain.has_configured_provider():
            try:
                context = "\n\n".join(state.research_notes)[:3000]
                critique = "\n".join(state.critique_feedback)
                data = await self.brain.generate_json(
                    messages=[
                        {
                            "role": "user",
                            "content": (
                                f"Goal: {state.user_query}\nTask: {step.task}\n"
                                f"Research Context:\n{context}\n"
                                f"Critic Feedback:\n{critique}\n"
                                f"Persistent Workspace Rules:\n{state.workspace_rules}"
                            ),
                        }
                    ],
                    system_prompt=(
                        "You are PCP 6.1's Coder Agent. Write clean, self-contained Python code to accomplish the task. "
                        "Do not import os.system/subprocess/socket/network libs. Print clear verified results. "
                        "Use workspace file tools for explicit project-file edits; never access .env or paths outside workspace."
                    ),
                    schema_hint='{"code": "print(1+1)", "explanation": "..."}',
                    role="coder",
                )
                code_block = str(data.get("code", "")).strip()
            except Exception:
                code_block = ""

        if code_block:
            res, trace = await self.tools.invoke("python_sandbox", code=code_block)
            state.tool_traces.append(trace)
            state.artifacts.extend(res.artifacts)
            if res.success:
                completed = True
                output_summary = f"Sandbox execution succeeded:\n```python\n{code_block}\n```\nOutput:\n{res.text}"
            else:
                output_summary = f"Sandbox execution reported error: {res.error}\nCode:\n```python\n{code_block}\n```"
                # Self-heal once if Brain is available
                if self.brain is not None and self.brain.has_configured_provider():
                    try:
                        fix_data = await self.brain.generate_json(
                            messages=[
                                {
                                    "role": "user",
                                    "content": f"Fix this Python code error:\nError: {res.error}\nCode:\n{code_block}",
                                }
                            ],
                            system_prompt="Return fixed self-contained Python code.",
                            schema_hint='{"code": "..."}',
                            role="coder",
                        )
                        fixed_code = str(fix_data.get("code", "")).strip()
                        if fixed_code:
                            res2, trace2 = await self.tools.invoke("python_sandbox", code=fixed_code)
                            state.tool_traces.append(trace2)
                            state.artifacts.extend(res2.artifacts)
                            if res2.success:
                                completed = True
                                output_summary = f"Sandbox execution succeeded after fix:\n```python\n{fixed_code}\n```\nOutput:\n{res2.text}"
                    except Exception:
                        pass
        else:
            # Deterministic math fallback if task looks numeric
            math_res, m_trace = await self.tools.invoke("math_solver", expression=state.user_query)
            if math_res.success:
                state.tool_traces.append(m_trace)
                output_summary = f"Computed via Math Solver: {math_res.text}"
                completed = True
            else:
                output_summary = "Coder Agent prepared implementation notes without executing sandbox code."

        state.code_outputs.append(output_summary)
        step.done = completed
        step.status = "completed" if completed else "failed"
        step.error = "" if completed else output_summary[:500]
        elapsed = int((time.perf_counter() - start) * 1000)
        state.agent_steps.append(
            AgentStep(
                agent_name="Coder",
                action=step.task,
                output=output_summary[:600],
                status="completed" if completed else "failed",
                duration_ms=elapsed,
            )
        )
        return output_summary

    async def _write_workspace_change(
        self,
        state: SharedTaskState,
        step: PlanItem,
    ) -> tuple[str, bool]:
        if self.brain is None or not self.brain.has_configured_provider():
            return "Workspace edits require a configured language model.", False
        research_context = "\n\n".join(state.research_notes)[:3000]
        previous_feedback = "\n".join(state.critique_feedback)
        data = await self.brain.generate_json(
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Goal: {state.user_query}\nTask: {step.task}\n"
                        f"Workspace rules:\n{state.workspace_rules}\n"
                        f"Research context:\n{research_context}\n"
                        f"Previous feedback:\n{previous_feedback}"
                    ),
                }
            ],
            system_prompt=(
                "Create one focused workspace file edit that implements the user's request. "
                "Return the complete replacement file content and a workspace-relative path. "
                "Do not choose .env, environment files, binaries, or paths outside the workspace."
            ),
            schema_hint='{"path": "relative/path.py", "content": "complete file contents"}',
            role="coder",
        )
        path = str(data.get("path", "")).strip()
        content = data.get("content")
        if not path or not isinstance(content, str):
            return "Coder did not return a valid workspace path and file content.", False
        result, trace = await self.tools.invoke("write_file", path=path, content=content)
        state.tool_traces.append(trace)
        if not result.success or not isinstance(result.data, dict):
            return f"Workspace edit failed: {result.error or result.text}", False
        change = WorkspaceChange(
            path=str(result.data["path"]),
            content=str(result.data["content"]),
            diff=str(result.data["diff"]),
        )
        state.workspace_changes.append(change)
        state.artifacts.append(change.path)
        return f"Updated workspace file `{change.path}`.\n\n```diff\n{change.diff}\n```", True


def _extract_python_block(text: str) -> str:
    m = re.search(r"```(?:python|py)?\s*(.*?)```", text, flags=re.S | re.I)
    return m.group(1).strip() if m else ""


def _is_workspace_edit(text: str) -> bool:
    has_edit_verb = re.search(r"\b(edit|modify|create|write|update|patch|implement|fix|refactor)\b", text, re.I)
    has_workspace_target = re.search(
        r"\b(file|workspace|project|codebase|source|application|app|bug|component)\b",
        text,
        re.I,
    )
    return bool(has_edit_verb and has_workspace_target)
