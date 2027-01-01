"""Main PCP 6.1 Cognitive Orchestrator connecting all 7 architectural layers."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from pcp.agents.coordinator import MultiAgentCoordinator
from pcp.brain.base import (
    BrainNotConfiguredError,
    reasoning_effort,
    reset_reasoning_effort,
    set_reasoning_effort,
    track_models,
)
from pcp.brain.manager import BrainManager
from pcp import base_lm
from pcp.chat_learning import ChatLearner
from pcp.agents.code_agent import CodeAgent, CodeAgentResult
from pcp.config.loader import PCPConfig, load_config
from pcp.core.clarifier import AmbiguityClarifier
from pcp.core.identity import build_system_prompt
from pcp.core.language import detect_language, get_language_info
from pcp.core.access import current_access
from pcp.core.types import (
    AgentStep,
    AgentTaskProgress,
    Attachment,
    LanguageInfo,
    MemoryItem,
    MemoryProposal,
    PCPResponse,
    RouteDecision,
    RouteIntent,
    SafetyVerdict,
    SourceCitation,
    ToolCallTrace,
    TutorHint,
    VerificationReport,
    WorkspaceChange,
)
from pcp.extensions.plugins import PluginManager
from pcp.extensions.state import ExtensionState
from pcp.memory.manager import MemoryManager
from pcp.mcp_client import MCPClientManager
from pcp.projects import ProjectManager
from pcp.router.classifier import IntentRouter, temperature_for_query
from pcp.safety.guard import SafetyGuard
from pcp.skills.manager import LoadSkillTool, SkillManager, render_skills
from pcp.tools.registry import ToolRegistry, build_default_registry
from pcp.tools.base import ToolResult
from pcp.verification.engine import VerificationEngine
from pcp.workspace.commands import CommandExecutor
from pcp.workspace.code_workflows import CodeWorkflowService
from pcp.workspace.service import WorkspaceService

logger = logging.getLogger(__name__)

# Thinking depth per response mode. Extended Thinking raises any of them to "high".
# Deeper thinking costs tokens and time, not extra requests, so it suits the free quota.
_EFFORT_BY_MODE = {
    "critical": "low",
    "balanced": "low",
    "deep": "medium",
    "code": "medium",
    "ctf": "medium",
    "webctf": "medium",
}


class PCPOrchestrator:
    """End-to-end runtime engine for Pi Core Power 6.1."""

    def __init__(self, config: PCPConfig | None = None, root_dir: str | Path | None = None) -> None:
        self.config = config or load_config(root_dir=root_dir)
        self.brain = BrainManager(self.config)
        self.safety = SafetyGuard(enabled=self.config.settings.safety.enabled)
        self.memory = MemoryManager(self.config)
        self.workspace = WorkspaceService(self.config)
        self.command_executor = CommandExecutor(self.workspace)
        self.workspace_memory_id = "project:" + hashlib.sha256(
            str(self.workspace.root).encode("utf-8")
        ).hexdigest()[:16]
        self.tools: ToolRegistry = build_default_registry(
            self.config,
            self.brain,
            workspace=self.workspace,
            command_executor=self.command_executor,
        )
        self.extension_state = ExtensionState(
            self.config.resolve_path(self.config.settings.system.data_dir) / "extensions.json"
        )
        self.skills = SkillManager(self.config, self.extension_state)
        self.tools.register(LoadSkillTool(self.skills))
        from pcp.automation.scheduler import TaskScheduler
        from pcp.tools.automation_tools import (
            DeleteScheduledTaskTool,
            ListScheduledTasksTool,
            SaveSkillTool,
            ScheduleTaskTool,
        )

        self.scheduler = TaskScheduler(self.config.resolve_path(self.config.settings.memory.sqlite_path))
        self.tools.register(ScheduleTaskTool(self.scheduler))
        self.tools.register(ListScheduledTasksTool(self.scheduler))
        self.tools.register(DeleteScheduledTaskTool(self.scheduler))
        self.tools.register(SaveSkillTool(self.skills))
        self.plugins = PluginManager(self.config, self.tools, self.skills, self.extension_state)
        self.code_agent = CodeAgent(self.brain, self.tools)
        self.projects = ProjectManager(self.config)
        self.mcp = MCPClientManager(self.config, self.tools)
        self.code_workflows = CodeWorkflowService(
            self.config,
            self.workspace,
            self.brain,
            self.command_executor,
        )
        self.router = IntentRouter(self.brain)
        self.clarifier = AmbiguityClarifier()
        self.verifier = VerificationEngine(self.config, self.brain, self.tools)
        self.multi_agent = MultiAgentCoordinator(self.config, self.brain, self.tools)

    def get_workspace_rules(self) -> str:
        """Read optional project instructions without exposing environment files."""
        rules_path = self.workspace.resolve("PCP_RULES.md")
        if not rules_path.is_file():
            return ""
        return str(self.workspace.read_file("PCP_RULES.md", max_chars=20_000)["content"])

    async def compact_session(
        self,
        session_id: str,
        user_id: str = "default",
        language: str = "en",
    ) -> dict[str, str]:
        messages = self.memory.short_term.get_recent_messages(
            session_id,
            max_turns=100,
            token_budget=40_000,
        )
        if not messages:
            raise ValueError("There is no conversation history to compact.")
        transcript = "\n".join(f"{message.role}: {message.content}" for message in messages)
        if self.brain.has_configured_provider():
            response = await self.brain.generate(
                messages=[{"role": "user", "content": transcript}],
                system_prompt=(
                    "Compress this conversation into a concise durable context block. Preserve user goals, "
                    "decisions, constraints, unresolved tasks, and important facts. Omit small talk and "
                    "do not invent details. Return only the summary."
                ),
                max_tokens=8000,
            )
            summary = response.content.strip()
        else:
            summary = transcript[-4800:]
        if not summary:
            raise RuntimeError("The conversation summary was empty; history was not compacted.")
        self.memory.short_term.compact_session(session_id, user_id, summary, language)
        return {"session_id": session_id, "summary": summary}

    async def run_due_schedules(self) -> list[dict[str, Any]]:
        """Execute all currently due scheduled tasks in owner context and store their outcomes."""
        from pcp.core.access import OWNER, reset_access, set_access

        async def _execute(task: dict[str, Any]) -> str:
            token = set_access(OWNER)
            try:
                resp = await self.handle_message(
                    text=task["prompt"],
                    session_id=f"schedule-{task['id']}",
                    user_id="scheduler",
                    skip_clarification=True,
                    mode="balanced",
                )
                return resp.answer
            finally:
                reset_access(token)

        return await self.scheduler.run_due(_execute)

    async def handle_message(self, *args: Any, **kwargs: Any) -> PCPResponse:
        """Answer one message. The chosen mode sets how deeply the model thinks for every call it makes."""
        token = set_reasoning_effort(_EFFORT_BY_MODE.get(str(kwargs.get("mode", "balanced")), "low"))
        try:
            return await self._handle_message(*args, **kwargs)
        finally:
            reset_reasoning_effort(token)

    async def _handle_message(
        self,
        text: str,
        session_id: str = "default",
        user_id: str = "default",
        attachments: list[Attachment] | None = None,
        preferred_language: str | None = None,
        force_multi_agent: bool = False,
        force_verify: bool | None = None,
        skip_clarification: bool = False,
        mode: str = "balanced",
        extended_thinking: bool = False,
        response_style: str = "normal",
        project_id: str | None = None,
        on_token: Callable[[str], Awaitable[None]] | None = None,
        on_event: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        practice_choices: str | None = None,
        tutor_hint: TutorHint | None = None,
        learn_topics: bool = False,
        chat_learner: ChatLearner | None = None,
    ) -> PCPResponse:
        start_time = time.perf_counter()
        used_models = track_models()
        first_token_ms: int | None = None

        async def emit_token(token: str) -> None:
            nonlocal first_token_ms
            if first_token_ms is None:
                first_token_ms = _elapsed_ms(start_time)
            if on_token is not None:
                await on_token(token)

        async def emit_event(event: dict[str, Any]) -> None:
            if on_event is not None:
                await on_event(event)

        attachments = attachments or []
        tool_traces: list[ToolCallTrace] = []
        agent_steps: list[AgentStep] = []
        artifacts: list[str] = []
        sources: list[SourceCitation] = []
        task_checklist: list[AgentTaskProgress] = []
        workspace_changes: list[WorkspaceChange] = []
        owner = current_access().owner
        # The owner's private project notes never go into a visitor's conversation.
        workspace_rules = self.get_workspace_rules() if owner else ""
        practice_command = re.match(r"^\s*/web-basics\s+(?:solve|ask)\b", text or "")
        skill, text = self.skills.split_command(text or "")
        if skill is not None and mode not in {"code", "ctf"} and skill.category == "ctf":
            mode = "ctf"
        compact_summary = self.memory.short_term.get_summary(session_id)
        if compact_summary:
            workspace_rules += f"\n\nCompact Conversation Context:\n{compact_summary}"
        project_sources: list[SourceCitation] = []
        project: dict[str, Any] | None = None
        if project_id and not practice_command:
            project = self.projects.get_project(project_id)
            if project["instructions"]:
                workspace_rules += f"\n\nProject Instructions ({project['name']}):\n{project['instructions']}"

        active_skills = [skill] if skill is not None else self.skills.select(text)
        if mode == "ctf" and (solver := self.skills.get("ctf-solver")) and solver not in active_skills:
            active_skills = [solver, *active_skills]
        if mode == "browser" and (browser_skill := self.skills.get("browser-inspect")) and browser_skill not in active_skills:
            active_skills = [browser_skill, *active_skills]
        if active_skills:
            workspace_rules += f"\n\n{render_skills(active_skills)}"

        # 0. Transcribe audio attachments if user sent voice without typed text
        user_text = (text or "").strip()
        for att in attachments:
            if att.kind == "audio" and not practice_command:
                stt_res, trace = await self.tools.invoke("voice_stt", audio_path=att.path, language=preferred_language)
                tool_traces.append(trace)
                if stt_res.success and stt_res.text:
                    user_text = f"{user_text}\n{stt_res.text}".strip() if user_text else stt_res.text
                elif not user_text:
                    return PCPResponse(
                        answer=stt_res.error,
                        session_id=session_id,
                        tool_traces=tool_traces,
                        latency_ms=_elapsed_ms(start_time),
                        ttft_ms=_elapsed_ms(start_time),
                    )

        # Choosing a project means its files matter. Retrieval ranks them by relevance to the question.
        if project_id and project is not None:
            project_chunks = await asyncio.to_thread(self.projects.retrieve, project_id, user_text, 5)
            if project_chunks:
                workspace_rules += "\n\nRelevant Project Knowledge:\n" + "\n\n".join(
                    f"[{chunk['name']}]\n{chunk['content']}" for chunk in project_chunks
                )
                project_sources = [
                    SourceCitation(
                        title=f"{project['name']} · {chunk['name']}",
                        url=f"project://{project_id}/{chunk['name']}",
                        snippet=chunk["content"][:500],
                        domain="project",
                    )
                    for chunk in project_chunks
                ]

        # 1. Detect Language (Hindi / Hinglish / English + 25+ languages)
        session_lang = preferred_language or self.memory.short_term.get_session_language(session_id)
        lang_info = detect_language(user_text, preferred_language=session_lang)
        self.memory.short_term.set_session_language(session_id, lang_info.code)

        # 2. Safety Pre-Check
        safety_in = self.safety.check_input(user_text, lang_code=lang_info.code)
        if self.router.is_emergency_query(user_text):
            emergency_answer = _emergency_guidance(lang_info.code)
            await emit_token(emergency_answer)
            return PCPResponse(
                answer=emergency_answer,
                session_id=session_id,
                language=lang_info,
                route=RouteDecision(
                    is_critical=True,
                    is_emergency=True,
                    reasoning="Immediate real-world emergency guidance fast path.",
                ),
                safety=SafetyVerdict(),
                provider_used="emergency-fast-path",
                model_used="static-guidance",
                latency_ms=_elapsed_ms(start_time),
                ttft_ms=first_token_ms or _elapsed_ms(start_time),
            )
        if not safety_in.allowed:
            return PCPResponse(
                answer=safety_in.localized_refusal,
                session_id=session_id,
                language=lang_info,
                safety=safety_in,
                latency_ms=_elapsed_ms(start_time),
                ttft_ms=_elapsed_ms(start_time),
            )

        # Web Practice has its own bounded calculator and local topic model.
        if practice_command:
            from pcp.custom_practice import answer_practice
            from pcp.tutor.model import MODEL_NAME as tutor_name
            from pcp.web_practice import PracticeError, USAGE, demonstrate

            lang_info = get_language_info("en" if preferred_language == "en" else "hinglish")
            match = re.fullmatch(r"solve\s+(all|[1-9]|10)", user_text)
            example = None
            feedback = None
            practice_model = ""
            try:
                if not skill or skill.source != "built-in":
                    raise PracticeError("The built-in web-basics skill is not enabled.")
                if attachments:
                    raise PracticeError(USAGE)
                if match:
                    answer = await asyncio.to_thread(demonstrate, match[1], lang_info.code, practice_choices)
                elif re.match(r"ask\b|solve\s+(?!\d+\b|https?://)", user_text):
                    parts = user_text.split(maxsplit=1)
                    question = parts[1] if len(parts) == 2 else ""
                    answer, example, feedback = await answer_practice(
                        question, self.brain, lang_info.code, tutor_hint, learn_topics)
                    if feedback and feedback["topic"] == "other":
                        # Offer local teaching controls without retaining unmatched text in chat history.
                        raise PracticeError(answer)
                    if feedback and feedback["personal"] and tutor_hint and tutor_hint.source == "weights":
                        practice_model = "Web Tutor · personal model"
                    elif feedback and feedback.get("lesson"):
                        practice_model = "Web Tutor · saved lesson" if feedback["personal"] else "Web Tutor · AI lesson"
                    elif feedback:
                        practice_model = tutor_name
                else:
                    raise PracticeError(USAGE)
                if not feedback or not feedback.get("lesson"):
                    for role, content in (("user", "/web-basics " + user_text), ("assistant", answer)):
                        self.memory.record_turn(session_id=session_id, role=role, content=content,
                                                language=lang_info.code, user_id=user_id)
            except PracticeError as exc:
                answer = str(exc)
            if not example:
                await emit_token(answer)
            return PCPResponse(
                answer=answer, session_id=session_id, language=lang_info, safety=safety_in,
                provider_used="local-practice" if current_access().local else "web-practice",
                tutor_feedback=feedback, practice_example=example,
                model_used=practice_model or (used_models[-1].model if used_models else ""),
                skills_used=[skill.name] if skill else [],
                latency_ms=_elapsed_ms(start_time), ttft_ms=first_token_ms or _elapsed_ms(start_time),
            )

        # A private fact may answer a direct lookup. Its text is never an
        # instruction to the general model, a tool, or a specialist agent.
        plain_turn = (chat_learner is not None and not attachments
                     and not project_id and not skill and mode in {"balanced", "deep", "critical"}
                     and not self.router.is_critical_query(user_text)
                     and not any(item.category == "ctf" for item in active_skills))
        standalone = bool(chat_learner and chat_learner.base_only)
        fact_turn = plain_turn and chat_learner.learn_facts and not standalone
        if fact_turn and not force_verify:
            learned = await chat_learner.lookup(user_text)
            if learned:
                card, report = learned
                source = {
                    "user": "Saved from your message · unverified",
                    "corrected": "Your correction · unverified",
                    "cited": "Saved from a reply with supporting source text",
                    "ai": "AI agreement · unverified",
                    "explanation": "Saved AI explanation · unverified",
                }[card["source"]]
                if lang_info.code == "hinglish":
                    source = {
                        "user": "Tumhare message se · verify nahi hua",
                        "corrected": "Tumhara correction · verify nahi hua",
                        "cited": "Pichhle jawab aur source mein mila",
                        "ai": "AI ke jawaab mile · verify nahi hua",
                        "explanation": "AI ka pichhla explanation · verify nahi hua",
                    }[card["source"]]
                value = card["value"]
                if len(value) <= 128 and "\n" not in value:
                    value = f"**{value}**"
                answer = f"{value}\n\n{card['topic']} · {source}"
                verdict = self.safety.check_output(answer, lang_code=lang_info.code)
                if verdict.allowed:
                    report.update(await chat_learner.prompt_step(user_text))
                    await emit_token(answer)
                    return PCPResponse(
                        answer=answer, session_id=session_id, language=lang_info, safety=verdict,
                        provider_used="private-facts", model_used=card["model"], chat_learning=report,
                        latency_ms=_elapsed_ms(start_time), ttft_ms=first_token_ms or _elapsed_ms(start_time),
                    )

        # Base-only requests never fall through to a provider, retrieval or tools.
        if standalone or (plain_turn and chat_learner.learn_base and not force_verify):
            generated = await chat_learner.compose(user_text) if plain_turn else ""
            if generated and not self.safety.check_output(generated, lang_code=lang_info.code).allowed:
                generated = ""
            if generated or standalone:
                report = await chat_learner.prompt_step(user_text) if plain_turn else {}
                report["base_used"] = bool(generated)
                answer = generated or ("Pi Seed could not produce a reliable reply. Try a simpler question "
                                       "or switch to Auto in Chat learning.")
                await emit_token(answer)
                return PCPResponse(
                    answer=answer, session_id=session_id, language=lang_info, safety=safety_in,
                    provider_used="pi-seed" if generated else "pi-seed-abstain",
                    model_used=base_lm.NAME, chat_learning=report,
                    latency_ms=_elapsed_ms(start_time), ttft_ms=first_token_ms or _elapsed_ms(start_time),
                )

        # 3. Route, retrieve memory, and prefetch research evidence concurrently.
        is_fast_path = mode == "critical" or self.router.is_critical_query(user_text)
        if is_fast_path:
            route = await self.router.route(
                text=user_text,
                attachments=attachments,
                force_multi_agent=force_multi_agent and mode not in {"critical", "deep"},
                force_verify=force_verify,
                mode=mode,
            )
            recent_history: list[Any] = []
            memories: list[MemoryItem] = []
            prefetched_web_search = None
        else:
            memory_task = asyncio.create_task(
                asyncio.to_thread(
                    self.memory.get_context,
                    session_id,
                    user_text,
                    user_id,
                    self.workspace_memory_id if owner else f"{user_id}:none",
                )
            )
            route_task = asyncio.create_task(
                self.router.route(
                    text=user_text,
                    attachments=attachments,
                    force_multi_agent=force_multi_agent,
                    force_verify=force_verify,
                    mode=mode,
                )
            )
            route = await route_task
            prefetched_web_search = None
            if "web_search" in route.recommended_tools:
                search_task = asyncio.create_task(
                    self.tools.invoke("web_search", query=user_text, max_results=5)
                )
                (recent_history, memories), prefetched_web_search = await asyncio.gather(
                    memory_task, search_task
                )
            else:
                recent_history, memories = await memory_task

        # 4. Consent-Gated Signal Detection
        if route.is_critical:
            saved_memories, pending_proposals = [], []
        else:
            saved_memories, pending_proposals = self.memory.process_memory_signals(
                user_text=user_text,
                user_id=user_id,
                lang_code=lang_info.code,
            )

        # Record user turn into short-term SQLite memory
        self.memory.record_turn(
            session_id=session_id,
            role="user",
            content=user_text,
            language=lang_info.code,
            user_id=user_id,
            metadata={"attachments": [a.model_dump() for a in attachments]},
        )

        # If pure explicit memory command ("remember that ..."), confirm immediately
        if saved_memories and len(user_text.split()) <= 25:
            ack = self._format_memory_saved_ack(saved_memories, lang_info)
            self.memory.record_turn(session_id=session_id, role="assistant", content=ack, language=lang_info.code, user_id=user_id)
            return PCPResponse(
                answer=ack,
                session_id=session_id,
                language=lang_info,
                safety=safety_in,
                verification=VerificationReport(
                    confidence_score=0.98,
                    confidence_band="high",
                    summary="Saved explicitly approved memory to ChromaDB.",
                ),
                latency_ms=_elapsed_ms(start_time),
                ttft_ms=_elapsed_ms(start_time),
            )

        # 5. Ambiguity Clarifier
        agent_mode = mode in {"code", "ctf", "browser"} and not route.is_critical and self.brain.has_active_provider()
        if not skip_clarification and not route.is_critical and not agent_mode and skill is None:
            is_ambig, questions = self.clarifier.inspect(
                text=user_text,
                attachments=attachments,
                recent_history=recent_history,
            )
            if is_ambig:
                clarify_msg = self.clarifier.localize_questions(questions, lang_info.code)
                self.memory.record_turn(
                    session_id=session_id,
                    role="assistant",
                    content=clarify_msg,
                    language=lang_info.code,
                    user_id=user_id,
                )
                return PCPResponse(
                    answer=clarify_msg,
                    session_id=session_id,
                    language=lang_info,
                    safety=safety_in,
                    route=RouteDecision(is_ambiguous=True, clarifying_questions=questions),
                    clarification_needed=True,
                    clarifying_questions=questions,
                    pending_memory_proposals=pending_proposals,
                    latency_ms=_elapsed_ms(start_time),
                    ttft_ms=_elapsed_ms(start_time),
                )

        # 6. Execution: Multi-Agent Mode vs Direct Tool-Augmented Mode
        # Personal preferences only affect presentation. Never use them for
        # routing, choosing tools, approvals, urgent tasks or specialist labs.
        if (self.router.is_critical_query(user_text) or mode == "ctf" or not user_text
                or any(item.category == "ctf" for item in active_skills)):
            chat_learner = None
        if chat_learner:
            guide = await chat_learner.guide(
                user_text, route.primary_intent, lang_info.code, response_style,
                allow_language=not preferred_language and not recent_history and not route.is_critical,
            )
            if chat_learner.language:
                lang_info = get_language_info(chat_learner.language)
                self.memory.short_term.set_session_language(session_id, lang_info.code)
            if guide:
                workspace_rules += "\n\n" + guide
        internal_thinking = ""
        draft_answer = ""
        provider_used = self.brain.active_provider_name
        model_used = self.brain.active_model_name
        reasoning_started = time.perf_counter()
        defer_multi_agent_stream = (
            route.needs_multi_agent
            and self.config.settings.multi_agent.enabled
            and on_token is not None
        )

        if agent_mode:
            files = "\n".join(f"- {att.path}" for att in attachments)
            try:
                outcome = await self.code_agent.run(
                    user_text,
                    mode=mode,
                    context="\n\n".join(filter(None, [
                        build_system_prompt(language=lang_info, memories=memories, include_cot_tags=False,
                                            response_style=response_style),
                        workspace_rules,
                        f"Other skills you can read with load_skill:\n{self.skills.catalog()}",
                        f"Files the user attached:\n{files}" if files else "",
                    ])),
                    history=[{"role": m.role, "content": m.content} for m in recent_history[-10:]],
                    on_event=emit_event if on_event is not None else None,
                )
            except Exception as exc:
                logger.exception("The agent stopped")
                outcome = CodeAgentResult(answer=f"The agent stopped before it finished: {exc}")
            draft_answer = outcome.answer
            tool_traces.extend(outcome.traces)
            agent_steps.extend(outcome.steps)
            workspace_changes.extend(outcome.changes)
            artifacts.extend(outcome.artifacts)
            sources.extend(outcome.sources)
        elif route.needs_multi_agent and self.config.settings.multi_agent.enabled:
            ma_state = await self.multi_agent.run(
                user_query=user_text,
                language=lang_info,
                attachments=attachments,
                memories=memories,
                on_token=None if defer_multi_agent_stream else (emit_token if on_token is not None else None),
                on_progress=emit_event if on_event is not None else None,
                workspace_rules=workspace_rules,
                extended_thinking=extended_thinking,
                response_style=response_style,
                answer_model=self.brain.reasoning_model_name if _wants_reasoning(route) else None,
            )
            draft_answer = ma_state.draft_answer
            internal_thinking = ma_state.internal_thinking if extended_thinking else ""
            sources.extend(ma_state.sources)
            tool_traces.extend(ma_state.tool_traces)
            agent_steps.extend(ma_state.agent_steps)
            artifacts.extend(ma_state.artifacts)
            task_checklist = [
                AgentTaskProgress(**step.to_dict())
                for step in ma_state.plan_items
            ]
            workspace_changes.extend(ma_state.workspace_changes)
        else:
            (
                draft_answer,
                internal_thinking,
                extra_sources,
                extra_traces,
                extra_artifacts,
                provider_used,
                model_used,
            ) = await self._execute_single_agent(
                user_text=user_text,
                lang_info=lang_info,
                route=route,
                attachments=attachments,
                recent_history=recent_history,
                memories=memories,
                mode=mode,
                on_token=emit_token if on_token is not None else None,
                prefetched_web_search=prefetched_web_search,
                workspace_rules=workspace_rules,
                extended_thinking=extended_thinking,
                response_style=response_style,
            )
            sources.extend(extra_sources)
            tool_traces.extend(extra_traces)
            artifacts.extend(extra_artifacts)
        if used_models and used_models[-1].model:
            # Report the model that answered, which can differ from the chosen one after a fallback.
            provider_used, model_used = used_models[-1].provider, used_models[-1].model
        sources.extend(project_sources)
        thinking_seconds = time.perf_counter() - reasoning_started if extended_thinking else 0.0

        # 7. Verification Engine (Self-Critique + Web Cross-Check + Hallucination Detector)
        verification_report: VerificationReport | None = None
        should_verify = (
            self.config.settings.verification.enabled
            and not route.is_critical
            and not agent_mode
            and (
                mode == "deep"
                or force_verify is True
                or route.needs_verification
                or route.primary_intent in {RouteIntent.RESEARCH, RouteIntent.AUTOMATION, RouteIntent.MATH, RouteIntent.CODE}
            )
        )
        if should_verify:
            allow_web = force_verify is True or (
                route.needs_verification
                and route.primary_intent in {RouteIntent.RESEARCH, RouteIntent.AUTOMATION}
            )
            draft_answer, verification_report = await self.verifier.verify(
                user_query=user_text,
                draft_answer=draft_answer,
                existing_sources=sources,
                tool_traces=tool_traces,
                enable_web_crosscheck=allow_web,
                lang_code=lang_info.code,
                quick=mode == "balanced",
            )

        # 8. Post-Execution Safety Check
        safety_out = self.safety.check_output(draft_answer, lang_code=lang_info.code)
        if not safety_out.allowed:
            draft_answer = safety_out.localized_refusal
        if defer_multi_agent_stream or agent_mode:
            await emit_token(draft_answer)

        # Record final assistant reply in short-term memory
        self.memory.record_turn(
            session_id=session_id,
            role="assistant",
            content=draft_answer,
            language=lang_info.code,
            user_id=user_id,
            metadata={"route": route.primary_intent.value},
        )

        dedup_artifacts = list(dict.fromkeys(artifacts))
        chat_learning = None
        if (chat_learner and safety_out.allowed and draft_answer.strip()
                and provider_used != "unconfigured"
                and not draft_answer.startswith(("LLM API request failed:", "The agent stopped before it finished:",
                                                 "Multi-agent plan prepared, but no cloud LLM"))):
            chat_learning = await chat_learner.finish(
                text=user_text if plain_turn and not pending_proposals and not saved_memories else "",
                allow_base=not (tool_traces or memories or sources or compact_summary or route.is_critical),
                answer=draft_answer, sources=sources, brain=self.brain,
            )
        return PCPResponse(
            answer=draft_answer,
            chat_learning=chat_learning,
            session_id=session_id,
            language=lang_info,
            route=route,
            verification=verification_report,
            safety=safety_out,
            pending_memory_proposals=pending_proposals,
            tool_traces=tool_traces,
            agent_steps=agent_steps,
            task_checklist=task_checklist,
            workspace_changes=workspace_changes,
            artifacts=dedup_artifacts,
            internal_thinking=internal_thinking,
            thinking_seconds=round(thinking_seconds, 2),
            sources=sources,
            model_used=model_used,
            provider_used=provider_used,
            model_requested=(
                self.brain.model_for_tier("fast") if route.is_critical
                else self.brain.agent_model_name if agent_mode
                else self.brain.reasoning_model_name if _wants_reasoning(route)
                else self.brain.active_model_name
            ) or "",
            skills_used=[item.name for item in active_skills],
            latency_ms=_elapsed_ms(start_time),
            ttft_ms=first_token_ms if first_token_ms is not None else _elapsed_ms(start_time),
        )

    async def _execute_single_agent(
        self,
        user_text: str,
        lang_info: LanguageInfo,
        route: RouteDecision,
        attachments: list[Attachment],
        recent_history: list[Any],
        memories: list[MemoryItem],
        mode: str = "balanced",
        on_token: Callable[[str], Awaitable[None]] | None = None,
        prefetched_web_search: tuple[ToolResult, ToolCallTrace] | None = None,
        workspace_rules: str = "",
        extended_thinking: bool = False,
        response_style: str = "normal",
    ) -> tuple[str, str, list[SourceCitation], list[ToolCallTrace], list[str], str, str]:
        tool_traces: list[ToolCallTrace] = []
        sources: list[SourceCitation] = []
        artifacts: list[str] = []
        evidence_blocks: list[str] = []

        # A. Process file / image attachments
        for att in attachments:
            if att.kind == "file":
                res, trace = await self.tools.invoke("file_reader", path=att.path)
                tool_traces.append(trace)
                if res.success:
                    evidence_blocks.append(f"[Attached File: {att.filename or att.path}]\n{res.text}")
                else:
                    evidence_blocks.append(f"[File Error: {res.error}]")
            elif att.kind == "image":
                res, trace = await self.tools.invoke("image_understand", path=att.path, prompt=user_text)
                tool_traces.append(trace)
                if res.success:
                    evidence_blocks.append(f"[Attached Image Analysis]\n{res.text}")
                else:
                    evidence_blocks.append(f"[Image Error: {res.error}]")

        # B. Execute relevant deterministic / API / web tools
        if "math_solver" in route.recommended_tools:
            math_out = await self._run_math_heuristic(user_text, tool_traces)
            if math_out:
                evidence_blocks.append(f"[Verified Math Solver]\n{math_out}")

        if "python_sandbox" in route.recommended_tools:
            code_block = _extract_python_code(user_text)
            if code_block:
                res, trace = await self.tools.invoke("python_sandbox", code=code_block)
                tool_traces.append(trace)
                artifacts.extend(res.artifacts)
                if res.success:
                    evidence_blocks.append(f"[Python Sandbox Execution Output]\n{res.text}")
                else:
                    evidence_blocks.append(f"[Python Sandbox Error]\n{res.error}")

        if "image_generate" in route.recommended_tools:
            res, trace = await self.tools.invoke("image_generate", prompt=user_text)
            tool_traces.append(trace)
            artifacts.extend(res.artifacts)
            if res.success:
                evidence_blocks.append(f"[Generated Image]\n{res.text}")
                return res.text, "", sources, tool_traces, artifacts, self.brain.active_provider_name, self.brain.active_model_name
            evidence_blocks.append(f"[Image Generation Notice]\n{res.error}")

        if "api_connector" in route.recommended_tools:
            api_block = await self._run_api_heuristic(user_text, tool_traces, sources)
            if api_block:
                evidence_blocks.append(f"[Live API Connector Data]\n{api_block}")

        explicit_urls = list(dict.fromkeys(
            u.rstrip(".,;:!?)") for u in re.findall(r"https?://[^\s<>'\"()]+", user_text, re.I)
        ))
        if explicit_urls:
            from pcp.core.access import tool_allowed

            has_browser = self.tools.get("browser_open") is not None and tool_allowed("browser")
            for url in explicit_urls[:2]:
                used_live = False
                if has_browser:
                    br_res, br_trace = await self.tools.invoke("browser_open", url=url)
                    tool_traces.append(br_trace)
                    if br_res.success:
                        used_live = True
                        sources.extend(br_res.sources)
                        evidence_blocks.append(f"[Live Browser Inspection: {url}]\n{br_res.text[:4000]}")
                        try:
                            await self.tools.invoke("browser_close")
                        except Exception:
                            pass
                if not used_live:
                    read_res, r_trace = await self.tools.invoke("web_read", url=url, max_chars=4000)
                    tool_traces.append(r_trace)
                    if read_res.success:
                        sources.extend(read_res.sources)
                        evidence_blocks.append(f"[Page Content: {url}]\n{read_res.text[:3000]}")

        if "web_search" in route.recommended_tools and not any(t.tool_name == "api_connector" and t.success for t in tool_traces):
            res, trace = prefetched_web_search or await self.tools.invoke(
                "web_search", query=user_text, max_results=5
            )
            tool_traces.append(trace)
            if res.success and res.sources:
                sources.extend(res.sources)
                evidence_blocks.append(f"[Live Web Search Results]\n{res.text}")
                if res.sources[0].url:
                    read_res, r_trace = await self.tools.invoke("web_read", url=res.sources[0].url, max_chars=4000)
                    tool_traces.append(r_trace)
                    if read_res.success:
                        evidence_blocks.append(f"[Top Page Content]\n{read_res.text[:2200]}")

        mcp_evidence = await self._run_mcp_tool_plan(user_text, tool_traces)
        if mcp_evidence:
            evidence_blocks.append(f"[Configured MCP Tool Results]\n{mcp_evidence}")

        # C. Synthesize response via Brain Layer
        sys_prompt = build_system_prompt(
            language=lang_info,
            memories=memories,
            require_verification=route.needs_verification,
            include_cot_tags=False,
            extended_thinking=extended_thinking,
            response_style=response_style,
        )
        if workspace_rules:
            sys_prompt += f"\n\nPersistent Workspace Rules:\n{workspace_rules}"
        if route.is_critical:
            sys_prompt += (
                "\n\nCRITICAL FAST PATH: Give concise, numbered, action-first steps. "
                "Put the safest immediate action first and avoid lengthy background."
            )
        messages = [{"role": m.role, "content": m.content} for m in recent_history[-12:]]
        user_payload = user_text
        if evidence_blocks:
            user_payload += (
                "\n\n---\nTool & Retrieval Evidence (use relevant successful results to answer the request; "
                "identify missing or failed evidence; never fabricate):\n"
                + "\n\n".join(evidence_blocks)
            )
        messages.append({"role": "user", "content": user_payload})

        try:
            selected_provider = self.brain.active_provider_name
            selected_model = self.brain.model_for_tier("fast") if route.is_critical else self.brain.active_model_name
            effort_token = None
            if _wants_reasoning(route):
                # A coding or maths question is one request, so it may use the stronger model's small
                # free quota. When that quota is used up, the provider falls back to the default model.
                selected_model = self.brain.reasoning_model_name
                if reasoning_effort() in {"", "low"}:
                    effort_token = set_reasoning_effort("medium")
            if on_token is not None and not extended_thinking:
                llm_resp = await self.brain.generate_stream(
                    messages=messages,
                    on_token=on_token,
                    system_prompt=sys_prompt,
                    temperature=temperature_for_query(user_text, route.primary_intent),
                    preferred_provider=selected_provider,
                    model=selected_model,
                )
            else:
                llm_resp = await self.brain.generate(
                    messages=messages,
                    system_prompt=sys_prompt,
                    temperature=temperature_for_query(user_text, route.primary_intent),
                    preferred_provider=selected_provider,
                    model=selected_model,
                    extended_thinking=extended_thinking,
                )
                if on_token is not None and llm_resp.content:
                    await on_token(llm_resp.content)
            if effort_token is not None:
                reset_reasoning_effort(effort_token)
            return (
                llm_resp.content,
                llm_resp.thinking if extended_thinking else "",
                sources,
                tool_traces,
                artifacts,
                llm_resp.provider,
                llm_resp.model,
            )
        except BrainNotConfiguredError as exc:
            # Graceful deterministic fallback when tools already solved the task (or explain setup clearly)
            if evidence_blocks:
                answer = "\n\n".join(evidence_blocks)
                if on_token is not None:
                    await on_token(answer)
                return answer, "", sources, tool_traces, artifacts, "local-tools", "deterministic"
            setup_hint = self._no_llm_fallback_message(lang_info.code, str(exc))
            return setup_hint, "", sources, tool_traces, artifacts, "unconfigured", "none"
        except Exception as exc:
            logger.exception("LLM request failed while answering user message")
            return (
                f"LLM API request failed: {exc}",
                "",
                sources,
                tool_traces,
                artifacts,
                self.brain.active_provider_name,
                self.brain.active_model_name,
            )

    async def _run_mcp_tool_plan(
        self,
        user_text: str,
        traces: list[ToolCallTrace],
    ) -> str:
        mcp_tools = [tool for tool in self.tools.available_tools() if tool["category"] == "mcp"]
        if not mcp_tools or not self.brain.has_configured_provider():
            return ""
        catalog = [
            {
                "name": item["name"],
                "description": item["description"],
                "parameters": item["parameters"],
            }
            for item in mcp_tools[:40]
        ]
        plan = await self.brain.generate_json(
            messages=[{"role": "user", "content": f"User request: {user_text}"}],
            system_prompt=(
                "Decide whether configured MCP tools are necessary to satisfy the user request. "
                "Return zero to three calls; use only exact tool names from this catalog and valid JSON arguments. "
                "Never call a tool merely to explore. Do not select tools that would cause unrelated side effects.\n"
                f"Tool catalog:\n{json.dumps(catalog, ensure_ascii=False)}"
            ),
            schema_hint='{"calls":[{"name":"mcp_server_tool","arguments":{}}]}',
        )
        calls = plan.get("calls", [])
        if not isinstance(calls, list):
            return ""
        allowed = {item["name"] for item in mcp_tools}
        results: list[str] = []
        for call in calls[:3]:
            if not isinstance(call, dict):
                continue
            name = call.get("name")
            arguments = call.get("arguments", {})
            if name not in allowed or not isinstance(arguments, dict):
                continue
            result, trace = await self.tools.invoke(name, **arguments)
            traces.append(trace)
            results.append(
                f"{name}: {result.text if result.success else 'Tool failed: ' + result.error}"
            )
        return "\n\n".join(results)

    async def _run_math_heuristic(self, text: str, traces: list[ToolCallTrace]) -> str:
        # Check unit conversion pattern e.g. "convert 100 km to miles" or "50 kg in lbs"
        unit_m = re.search(
            r"(?:convert\s+)?(-?\d+(?:\.\d+)?)\s*([a-zA-Z/]+)\s+(?:to|in|into)\s+([a-zA-Z/]+)",
            text,
            re.I,
        )
        if unit_m:
            val, u1, u2 = float(unit_m.group(1)), unit_m.group(2), unit_m.group(3)
            res, tr = await self.tools.invoke("math_solver", mode="convert_units", value=val, from_unit=u1, to_unit=u2)
            if res.success:
                traces.append(tr)
                return res.text

        # Check equation / expression pattern
        expr_candidate = text
        for prefix in ("calculate", "compute", "solve", "evaluate", "simplify", "what is", "what's", "find"):
            expr_candidate = re.sub(rf"^\s*{prefix}\b[:\s]*", "", expr_candidate, flags=re.I)
        expr_candidate = expr_candidate.strip(" ?.!")

        mode = "solve" if "=" in expr_candidate else "evaluate"
        if re.search(r"\b(derivative|differentiate|d/dx)\b", text, re.I):
            mode = "differentiate"
            expr_candidate = re.sub(r".*?\bof\b", "", text, flags=re.I).strip(" ?.!")
        elif re.search(r"\b(integrate|integral)\b", text, re.I):
            mode = "integrate"
            expr_candidate = re.sub(r".*?\bof\b", "", text, flags=re.I).strip(" ?.!")

        res, tr = await self.tools.invoke("math_solver", mode=mode, expression=expr_candidate)
        if res.success:
            traces.append(tr)
            return res.text
        return ""

    async def _run_api_heuristic(
        self,
        text: str,
        traces: list[ToolCallTrace],
        sources: list[SourceCitation],
    ) -> str:
        low = text.lower()
        if any(w in low for w in ("weather", "temperature", "forecast", "mausam")):
            city = _extract_after_preposition(text, ("in", "at", "for", "of", "ka")) or text
            res, tr = await self.tools.invoke("api_connector", service="weather", query=city)
            traces.append(tr)
            sources.extend(res.sources)
            return res.text if res.success else res.error

        fx_m = re.search(r"(\d+(?:\.\d+)?)?\s*([A-Z]{3})\s+(?:to|in|into)\s+([A-Z]{3})\b", text)
        if fx_m or any(w in low for w in ("exchange rate", "currency", "usd", "inr", "eur")):
            amt = float(fx_m.group(1)) if (fx_m and fx_m.group(1)) else 1.0
            base = fx_m.group(2) if fx_m else "USD"
            target = fx_m.group(3) if fx_m else "INR"
            res, tr = await self.tools.invoke("api_connector", service="fx", amount=amt, query=base, to_query=target)
            traces.append(tr)
            sources.extend(res.sources)
            return res.text if res.success else ""

        if any(w in low for w in ("news", "headlines", "khabar", "samachar")):
            topic = "india" if "india" in low else ("tech" if "tech" in low else "world")
            res, tr = await self.tools.invoke("api_connector", service="news", query=topic)
            traces.append(tr)
            sources.extend(res.sources)
            return res.text if res.success else ""

        dist_m = re.search(r"distance\s+(?:between|from)\s+(.+?)\s+(?:and|to)\s+(.+?)[?.!]*$", text, re.I)
        if dist_m:
            res, tr = await self.tools.invoke(
                "api_connector", service="distance", query=dist_m.group(1).strip(), to_query=dist_m.group(2).strip()
            )
            traces.append(tr)
            return res.text if res.success else ""

        if any(w in low for w in ("coordinates", "latitude", "longitude", "where is", "location of")):
            place = _extract_after_preposition(text, ("of", "for", "is")) or text
            res, tr = await self.tools.invoke("api_connector", service="maps", query=place)
            traces.append(tr)
            sources.extend(res.sources)
            return res.text if res.success else ""

        return ""

    @staticmethod
    def _format_memory_saved_ack(saved: list[MemoryItem], lang_info: LanguageInfo) -> str:
        joined = "; ".join(f'"{m.content}"' for m in saved)
        if lang_info.code == "hi":
            return f"जी बिल्कुल, मैंने आपकी अनुमति से इसे लॉन्ग-टर्म मेमोरी में सुरक्षित कर लिया है: {joined}"
        if lang_info.code == "hinglish":
            return f"Done! Maine aapki permission se yeh long-term memory me save kar liya hai: {joined}"
        return f"Got it — I've saved that to your long-term memory: {joined}"

    @staticmethod
    def _no_llm_fallback_message(lang_code: str, error_detail: str) -> str:
        if lang_code == "hi":
            return (
                "अभी कोई LLM API कुंजी (GEMINI_API_KEY / ANTHROPIC_API_KEY / OPENAI_API_KEY) सेट नहीं है, "
                "इसलिए मैं सामान्य चैट जनरेट नहीं कर पा रहा हूँ।\n"
                "कृपया `.env` में API Key जोड़ें या लोकल Ollama चुनें। (गणित सॉल्वर, Python सैंडबॉक्स, फ़ाइल रीडर/राइटर, और वेदर/मैप्स/फ़ॉरेक्स टूल्स बिना API कुंजी के भी चलते हैं!)"
            )
        if lang_code == "hinglish":
            return (
                "Abhi koi LLM API key (`GEMINI_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`) configured nahi hai, "
                "isliye open-ended AI chat run nahi ho pa rahi.\n"
                "`.env` me API key add karein ya local Ollama use karein. Baaki Math Solver, Python Sandbox, PDF/DOCX/XLSX tools aur Weather/News/FX connectors bina key ke bhi live chalte hain!"
            )
        return (
            "I'm ready, but no cloud LLM API key is configured yet (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, or `OPENAI_API_KEY`).\n\n"
            "- Add an API key to `.env` (or switch to `local` in `config/models.yaml` for Ollama).\n"
            "- Built-in Math Solver, Python Sandbox, PDF/DOCX/XLSX/CSV tools, ChromaDB Memory, and live Weather/Maps/FX/News APIs already work without an LLM key.\n\n"
            f"Details: {error_detail}"
        )


def _elapsed_ms(start_time: float) -> int:
    return int((time.perf_counter() - start_time) * 1000)


def _extract_python_code(text: str) -> str:
    m = re.search(r"```(?:python|py)?\s*(.*?)```", text, flags=re.S | re.I)
    return m.group(1).strip() if m else ""


def _emergency_guidance(lang_code: str) -> str:
    if lang_code == "hi":
        return (
            "1. अभी आपातकालीन सेवा को कॉल करें: भारत में 112 (एम्बुलेंस 108, जहाँ उपलब्ध हो); "
            "अन्य जगह स्थानीय आपातकालीन नंबर पर कॉल करें।\n"
            "2. सुरक्षित जगह जाएँ और पास के किसी व्यक्ति को साथ रहने तथा मदद बुलाने को कहें।\n"
            "3. ऑपरेटर के निर्देश मानें। बेहोशी, सांस की परेशानी, गंभीर चोट या ज़हर/ओवरडोज़ में "
            "क्या हुआ और कब हुआ, यह बताएं; उल्टी कराने की कोशिश न करें।"
        )
    if lang_code == "hinglish":
        return (
            "1. Abhi emergency services ko call karein: India me 112 (ambulance 108, jahan available ho); "
            "warna apna local emergency number call karein.\n"
            "2. Safe jagah par jaiye aur kisi paas ke vyakti ko saath rehne aur help bulane ko kahiye.\n"
            "3. Dispatcher ke instructions follow karein. Behoshi, saans ki dikkat, serious injury ya "
            "poisoning/overdose me kya aur kab hua batayein; vomiting induce na karein."
        )
    return (
        "1. Call emergency services now: 112 in India (ambulance 108 where available), or your local "
        "emergency number elsewhere.\n"
        "2. Move to a safe place and ask someone nearby to stay with you and call for help.\n"
        "3. Follow the dispatcher’s instructions. For unconsciousness, breathing trouble, serious injury, "
        "poisoning, or overdose, tell responders what happened and when; do not induce vomiting."
    )


def _wants_reasoning(route: RouteDecision) -> bool:
    """Coding and maths questions get the stronger model and more thinking; urgent ones stay fast."""
    return not route.is_critical and route.primary_intent in {RouteIntent.CODE, RouteIntent.MATH}


def _extract_after_preposition(text: str, preps: tuple[str, ...]) -> str:
    pattern = r"\b(?:" + "|".join(preps) + r")\s+([A-Za-z0-9 ,.-]+?)[?.!]*$"
    m = re.search(pattern, text.strip(), re.I)
    return m.group(1).strip() if m else ""
