"""The agent loop: Observe -> Hypothesise -> Act -> Analyse -> Repeat.

It knows nothing about HTTP or the database, so the web app and the benchmark
run exactly the same code. Progress goes to a `Sink`.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..llm.client import LLM, ChatMessage, Completion, ToolCall, estimate_tokens, strip_tool_text
from .flags import FlagEvidence
from .strategy import StrategyTracker
from .tools import TOOLS, Toolbox, ToolResult, clip

CALLS_PER_TURN = 4
NUDGE = ("No tool call was made. If you need more information, call a tool now. If the flag is in a tool result, call "
         "submit_flag. If you are finished or stuck, explain your findings in plain text.")


@dataclass
class AgentState:
    """Everything needed to pause and resume a run. JSON-serialisable."""

    messages: list[ChatMessage] = field(default_factory=list)
    evidence: FlagEvidence = field(default_factory=FlagEvidence)
    strategy: StrategyTracker = field(default_factory=StrategyTracker)
    steps: int = 0

    def dump(self) -> dict[str, Any]:
        e, s = self.evidence, self.strategy
        return {"messages": self.messages, "steps": self.steps,
                "evidence": {"formats": e.formats, "verified": e.verified, "authored": e.authored},
                "strategy": {"failures": dict(s.failures), "seen_outputs": s.seen_outputs}}

    @classmethod
    def load(cls, data: dict[str, Any]) -> AgentState:
        s = data["strategy"]
        return cls(messages=data["messages"], steps=data["steps"], evidence=FlagEvidence(**data["evidence"]),
                   strategy=StrategyTracker(Counter(s["failures"]), s["seen_outputs"]))


@dataclass
class Outcome:
    status: str  # solved | answered | max_steps
    flag: str | None = None
    vulnerability: str = ""
    text: str = ""
    steps: int = 0


class Sink(Protocol):
    """Receives progress. The web app stores and broadcasts it; the benchmark counts it."""

    async def token(self, text: str) -> None: ...
    async def message(self, text: str) -> None: ...
    async def step_started(self, index: int, call: ToolCall) -> str: ...
    async def step_output(self, step_id: str, data: bytes) -> None: ...
    async def step_finished(self, step_id: str, result: ToolResult) -> None: ...
    async def candidate(self, flag: str, source: str) -> None: ...
    async def checkpoint(self, state: AgentState) -> None: ...


def compact(messages: list[ChatMessage], budget: int) -> list[ChatMessage]:
    """Fit the context window: shorten the oldest tool results, then drop the oldest turns.

    The system prompt and the first user message (the task) always stay. A tool
    result is never separated from the call that asked for it.
    """
    out = [dict(m) for m in messages]
    keep_recent = 6
    for m in out[2:-keep_recent]:
        if estimate_tokens(out) <= budget:
            return out
        if m["role"] == "tool" and len(m["content"]) > 400:
            m["content"] = m["content"][:300] + "\n[older output shortened]"
    while estimate_tokens(out) > budget and len(out) > 2 + keep_recent:
        del out[2]
        while len(out) > 2 and out[2]["role"] == "tool":
            del out[2]
    return out


class Agent:
    def __init__(self, llm: LLM, tools: Toolbox, sink: Sink, max_steps: int = 25) -> None:
        self.llm, self.tools, self.sink, self.max_steps = llm, tools, sink, max_steps

    async def run(self, state: AgentState) -> Outcome:
        limit = state.steps + self.max_steps
        nudged, acted, text = False, False, ""
        while state.steps < limit:
            text, calls = await self._think(state)
            if not calls:
                single = list(state.evidence.verified)
                if len(single) == 1 and single[0] in text:  # it reported the proven flag but forgot to submit it
                    return Outcome("solved", flag=single[0], text=text, steps=state.steps)
                if not acted or nudged:
                    return Outcome("answered", text=text, steps=state.steps)
                nudged = True
                state.messages.append({"role": "user", "content": NUDGE})
                continue
            nudged, acted = False, True
            for call in calls:
                state.steps += 1
                if outcome := await self._act(state, call):
                    return outcome
            await self.sink.checkpoint(state)
        return Outcome("max_steps", text=text, steps=state.steps)

    async def _think(self, state: AgentState) -> tuple[str, list[ToolCall]]:
        profile = self.llm.profile
        budget = profile.context_tokens - profile.max_output_tokens - estimate_tokens(TOOLS)
        completion = Completion()
        async for piece in self.llm.stream(compact(state.messages, budget), TOOLS):
            if isinstance(piece, Completion):
                completion = piece
            else:
                await self.sink.token(piece)
        calls = completion.tool_calls[:CALLS_PER_TURN]
        text = strip_tool_text(completion.text) if calls else completion.text.strip()
        await self.sink.message(text)
        entry: ChatMessage = {"role": "assistant", "content": text}
        if calls:
            entry["tool_calls"] = [{"id": c.id, "type": "function", "function": {
                "name": c.name, "arguments": json.dumps(c.arguments)}} for c in calls]
        state.messages.append(entry)
        return text, calls

    async def _act(self, state: AgentState, call: ToolCall) -> Outcome | None:
        step_id = await self.sink.step_started(state.steps, call)
        if call.name == "submit_flag" and not call.error:
            flag = str(call.arguments.get("flag", "")).strip()
            reason = state.evidence.check(flag)
            result = ToolResult(reason or "ACCEPTED", ok=reason is None)
            await self._finish(state, call, step_id, result)
            if reason is None:
                return Outcome("solved", flag=flag, steps=state.steps,
                               vulnerability=str(call.arguments.get("vulnerability", "")))
            return None

        approach, subject = str(call.arguments.get("approach", "")), self._subject(call)
        if reason := state.strategy.blocked(approach, subject):
            await self._finish(state, call, step_id, ToolResult(reason, ok=False))
            return None
        # Remember what the model wrote BEFORE looking at the output.
        for key, value in call.arguments.items():
            if isinstance(value, str) and key not in ("observation", "hypothesis", "approach"):
                state.evidence.note_authored(value)

        async def on_output(data: bytes) -> None:
            await self.sink.step_output(step_id, data)

        result = await self.tools.call(call, on_output)
        notes = []
        if result.evidence:
            source = f"step {state.steps}: {call.name} {subject}"[:500]
            for flag in state.evidence.observe(result.text, source):
                await self.sink.candidate(flag, source)
                notes.append(f"[forge] This output contains a possible flag: {flag}\n"
                             "If it answers the challenge (and is not a decoy), call submit_flag.")
        if call.name != "write_file":
            if switch := state.strategy.record(approach, subject, result.ok, result.text):
                notes.append(switch)
        await self._finish(state, call, step_id, result, notes)
        return None

    async def _finish(self, state: AgentState, call: ToolCall, step_id: str, result: ToolResult,
                      notes: list[str] | None = None) -> None:
        await self.sink.step_finished(step_id, result)
        body = clip(result.text)
        if result.evidence:
            body = f"<tool_output>\n{body}\n</tool_output>"
        state.messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name,
                               "content": "\n\n".join([body, *(notes or [])])})

    @staticmethod
    def _subject(call: ToolCall) -> str:
        args = call.arguments
        return str(args.get("command") or args.get("path") or args.get("query") or "")

