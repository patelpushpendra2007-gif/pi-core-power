"""Researcher Agent — gathers verified web evidence, API data, and attachment contents."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from pcp.agents.base import PlanItem, SharedTaskState
from pcp.core.types import AgentStep

if TYPE_CHECKING:
    from pcp.brain.manager import BrainManager
    from pcp.tools.registry import ToolRegistry


class ResearcherAgent:
    """Collects grounded facts from attached files, external APIs, and web search."""

    def __init__(self, brain: BrainManager | None, tools: ToolRegistry) -> None:
        self.brain = brain
        self.tools = tools

    async def execute_step(self, state: SharedTaskState, step: PlanItem) -> str:
        start = time.perf_counter()
        notes: list[str] = []

        # 1. Inspect any attached files first
        for att in state.attachments:
            if att.kind == "file":
                res, trace = await self.tools.invoke("file_reader", path=att.path)
                state.tool_traces.append(trace)
                if res.success:
                    notes.append(f"[File {att.filename or att.path}]\n{res.text[:2500]}")
            elif att.kind == "image":
                res, trace = await self.tools.invoke("image_understand", path=att.path, prompt=state.user_query)
                state.tool_traces.append(trace)
                if res.success:
                    notes.append(f"[Image {att.filename or att.path}]\n{res.text}")

        # 2. Generate focused search query (via Brain if available, else direct task/query)
        search_queries = [state.user_query]
        if self.brain is not None and self.brain.has_configured_provider():
            try:
                q_data = await self.brain.generate_json(
                    messages=[{"role": "user", "content": f"Goal: {state.user_query}\nTask: {step.task}"}],
                    system_prompt=(
                        "Create two or three distinct, concise web search queries for the research task. "
                        "Prefer primary sources and documentation."
                    ),
                    schema_hint='{"queries": ["..."]}',
                    role="researcher",
                )
                proposed = q_data.get("queries")
                if isinstance(proposed, list):
                    search_queries = [str(query).strip() for query in proposed[:3] if str(query).strip()]
                elif q_data.get("query"):
                    search_queries = [str(q_data["query"]).strip()]
            except Exception:
                search_queries = [state.user_query]

        discovered_urls: list[str] = []
        successful_search = False
        for search_query in search_queries[:3]:
            search_res, trace = await self.tools.invoke("web_search", query=search_query, max_results=4)
            state.tool_traces.append(trace)
            if not search_res.success:
                continue
            successful_search = True
            notes.append(f"[Web Search '{search_query}']\n{search_res.text}")
            for src in search_res.sources:
                if src.url and all(s.url != src.url for s in state.sources):
                    state.sources.append(src)
                if src.url and src.url not in discovered_urls:
                    discovered_urls.append(src.url)

        for url in discovered_urls[:3]:
            read_res, read_trace = await self.tools.invoke("web_read", url=url, max_chars=4000)
            state.tool_traces.append(read_trace)
            if read_res.success:
                notes.append(f"[Page Read {url}]\n{read_res.text[:2500]}")

        if not successful_search and not notes:
            notes.append("Web search returned no live results; verify claims cautiously.")

        combined = "\n\n".join(notes)
        state.research_notes.append(combined)
        step.done = successful_search or bool(state.attachments)
        step.status = "completed" if step.done else "failed"
        step.error = "" if step.done else "Research search failed or returned no usable sources."
        elapsed = int((time.perf_counter() - start) * 1000)
        state.agent_steps.append(
            AgentStep(
                agent_name="Researcher",
                action=step.task,
                output=combined[:600],
                status=step.status,
                duration_ms=elapsed,
            )
        )
        return combined
