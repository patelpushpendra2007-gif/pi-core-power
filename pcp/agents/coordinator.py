"""Multi-Agent Coordinator orchestrating Planner -> Researcher -> Coder -> Critic."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging
from typing import TYPE_CHECKING

from pcp.agents.base import PlanItem, SharedTaskState
from pcp.agents.coder import CoderAgent
from pcp.agents.critic import CriticAgent
from pcp.agents.planner import PlannerAgent
from pcp.agents.researcher import ResearcherAgent
from pcp.core.identity import build_system_prompt
from pcp.core.types import Attachment, LanguageInfo, MemoryItem
from pcp.router.classifier import temperature_for_query

if TYPE_CHECKING:
    from pcp.brain.manager import BrainManager
    from pcp.config.loader import PCPConfig
    from pcp.tools.registry import ToolRegistry


logger = logging.getLogger(__name__)


class MultiAgentCoordinator:
    """Runs collaborative multi-agent execution with parallel research and Critic-driven revisions."""

    def __init__(self, config: PCPConfig, brain: BrainManager | None, tools: ToolRegistry) -> None:
        self.config = config
        self.brain = brain
        self.tools = tools
        self.planner = PlannerAgent(brain)
        self.researcher = ResearcherAgent(brain, tools)
        self.coder = CoderAgent(brain, tools)
        self.critic = CriticAgent(brain)

    async def _run_step_with_retries(
        self,
        state: SharedTaskState,
        step: PlanItem,
        max_attempts: int,
        on_progress: Callable[[dict[str, object]], Awaitable[None]] | None,
    ) -> None:
        step.done = False
        for attempt in range(max_attempts):
            step.status = "running"
            step.attempts += 1
            if attempt:
                state.critique_feedback.append(
                    f"Retry step {step.step_id}; correct the previous failure: {step.error}"
                )
            if on_progress is not None:
                await on_progress({"event": "task_update", "task": step.to_dict()})
            try:
                if step.assigned_agent == "Researcher":
                    await self.researcher.execute_step(state, step)
                else:
                    await self.coder.execute_step(state, step)
            except Exception as exc:
                step.done = False
                step.status = "failed"
                step.error = str(exc)[:1000]
            if step.done:
                break
            step.status = "failed"
            if on_progress is not None:
                await on_progress({"event": "task_update", "task": step.to_dict()})
        if on_progress is not None:
            await on_progress({"event": "task_update", "task": step.to_dict()})

    async def run(
        self,
        user_query: str,
        language: LanguageInfo,
        attachments: list[Attachment] | None = None,
        memories: list[MemoryItem] | None = None,
        on_token: Callable[[str], Awaitable[None]] | None = None,
        on_progress: Callable[[dict[str, object]], Awaitable[None]] | None = None,
        workspace_rules: str = "",
        extended_thinking: bool = False,
        response_style: str = "normal",
        answer_model: str | None = None,
    ) -> SharedTaskState:
        state = SharedTaskState(
            user_query=user_query,
            language=language,
            attachments=attachments or [],
            memories=memories or [],
            workspace_rules=workspace_rules,
        )
        ma_cfg = self.config.settings.multi_agent

        plan = await self.planner.plan(state, max_steps=ma_cfg.max_steps)
        if on_progress is not None:
            await on_progress({"event": "plan", "tasks": [step.to_dict() for step in plan]})

        max_attempts = min(max(1, ma_cfg.max_revisions + 1), 3)
        for revision_round in range(ma_cfg.max_revisions + 1):
            if revision_round == 0:
                research_steps = [step for step in plan if not step.done and step.assigned_agent == "Researcher"]
                if len(research_steps) > 1:
                    await asyncio.gather(
                        *(
                            self._run_step_with_retries(state, step, max_attempts, on_progress)
                            for step in research_steps
                        )
                    )
                elif len(research_steps) == 1:
                    await self._run_step_with_retries(state, research_steps[0], max_attempts, on_progress)
                for step in plan:
                    if step.done or step.assigned_agent == "Researcher":
                        continue
                    await self._run_step_with_retries(state, step, max_attempts, on_progress)
            else:
                for step in plan:
                    if step.assigned_agent != "Coder":
                        continue
                    await self._run_step_with_retries(state, step, max_attempts, on_progress)

            await self._synthesize_draft(
                state,
                extended_thinking=extended_thinking,
                response_style=response_style,
                answer_model=answer_model,
            )
            approved, feedback = await self.critic.review(state)
            if on_progress is not None:
                await on_progress(
                    {
                        "event": "verification",
                        "status": "completed" if approved else "failed",
                    }
                )
            if approved:
                break

        if on_token is not None and not extended_thinking and state.draft_answer:
            await on_token(state.draft_answer)

        return state

    async def _synthesize_draft(
        self,
        state: SharedTaskState,
        extended_thinking: bool = False,
        response_style: str = "normal",
        answer_model: str | None = None,
    ) -> None:
        provider_error = ""
        evidence = "\n\n".join(state.research_notes + state.code_outputs).strip()
        if self.brain is not None and self.brain.has_configured_provider():
            try:
                sys_prompt = build_system_prompt(
                    language=state.language,
                    memories=state.memories,
                    require_verification=True,
                    include_cot_tags=False,
                    extended_thinking=extended_thinking,
                    response_style=response_style,
                )
                if state.workspace_rules:
                    sys_prompt += f"\n\nPersistent Workspace Rules:\n{state.workspace_rules}"
                messages = [
                    {
                        "role": "user",
                        "content": (
                            f"User Request: {state.user_query}\n\n"
                            f"Agent Plan:\n"
                            + "\n".join(f"- [{p.assigned_agent}] {p.task}" for p in state.plan_items)
                            + f"\n\nCollected Evidence & Code Outputs:\n{evidence or '(none)'}\n\n"
                            "Synthesize a clean, accurate, well-structured final response."
                        ),
                    }
                ]
                resp = await self.brain.generate(
                    messages=messages,
                    system_prompt=sys_prompt,
                    temperature=temperature_for_query(state.user_query),
                    role=None if answer_model else "planner",
                    model=answer_model,
                    preferred_provider=self.brain.active_provider_name if answer_model else None,
                    extended_thinking=extended_thinking,
                )
                state.internal_thinking = resp.thinking
                state.draft_answer = resp.content.strip()
                return
            except Exception as exc:
                logger.exception("The final answer could not be written")
                provider_error = f"LLM API request failed: {exc}"

        # Structured deterministic synthesis if no cloud LLM key is configured
        sections: list[str] = []
        if state.code_outputs:
            sections.append("### Execution & Computation Results\n" + "\n\n".join(state.code_outputs))
        if state.research_notes:
            sections.append("### Research Findings\n" + "\n\n".join(state.research_notes)[:3000])
        if provider_error:
            sections.insert(0, provider_error)
        if not sections:
            sections.append(
                "Multi-agent plan prepared, but no cloud LLM API key is configured for natural-language synthesis. "
                "Add GEMINI_API_KEY, ANTHROPIC_API_KEY, or OPENAI_API_KEY in `.env`."
            )
        state.draft_answer = "\n\n".join(sections)
