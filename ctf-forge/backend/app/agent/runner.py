"""Runs the agent for a web session: stores progress, broadcasts it, stops and resumes."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from sqlalchemy import select

from ..db import db
from ..llm.client import Completion, LLMError, ToolCall
from ..models import File, Flag, Message, Session, Step, User, now
from ..sandbox.base import SandboxError
from ..sandbox.manager import SessionSandbox
from ..schemas import FlagOut, MessageOut, SessionOut, StepOut, UserSettings
from ..services import services
from . import writeup
from .flags import FlagEvidence
from .loop import Agent, AgentState, Outcome
from .prompts import system_prompt
from .strategy import StrategyTracker
from .tools import Toolbox, ToolResult

log = logging.getLogger("forge.agent")
MAX_STORED_OUTPUT = 200_000


def describe_file(file: File) -> str:
    """One prompt entry per upload, with the triage facts that matter."""
    t = file.triage or {}
    lines = [f"/challenge/{file.name} ({file.size} bytes): {t.get('type', 'not analysed')}"]
    if t.get("checksec"):
        lines.append("  checksec: " + ", ".join(f"{k}={v}" for k, v in t["checksec"].items()))
    if t.get("entropy", 0) > 7.5:
        lines.append(f"  entropy {t['entropy']}: compressed or encrypted")
    if interesting := (t.get("strings") or {}).get("interesting"):
        lines.append("  strings: " + " | ".join(interesting[:8])[:500])
    if len(walk := t.get("binwalk") or []) > 1:
        lines.append("  binwalk: " + "; ".join(f"{w['offset']}: {w['description'][:60]}" for w in walk[:6]))
    if archive := t.get("archive"):
        lines.append(f"  extracted to {archive['dest']}: " + ", ".join(
            f["path"].rsplit("/", 1)[-1] for f in archive["files"][:15]))
        if archive.get("encrypted"):
            lines.append("  the archive needs a password")
    return "\n".join(lines)


class WebSink:
    """Stores each event, then sends it to the browser."""

    def __init__(self, sid: str) -> None:
        self.sid = sid

    async def emit(self, kind: str, **data: Any) -> None:
        await services.hub.publish(self.sid, {"type": kind, **data})

    async def token(self, text: str) -> None:
        await self.emit("token", text=text)

    async def message(self, text: str) -> None:
        if not text:
            await self.emit("message.discard")
            return
        async with db.session() as s:
            row = Message(session_id=self.sid, role="assistant", content=text.replace("\0", ""))
            s.add(row)
            await s.commit()
            await self.emit("message", message=MessageOut.model_validate(row).model_dump(mode="json"))

    async def step_started(self, index: int, call: ToolCall) -> str:
        args = dict(call.arguments)
        meta = {k: str(args.pop(k, "") or "") for k in ("observation", "hypothesis", "approach")}
        async with db.session() as s:
            row = Step(session_id=self.sid, index=index, tool=call.name[:40], args=args, output="",
                       observation=meta["observation"], hypothesis=meta["hypothesis"], approach=meta["approach"][:200])
            s.add(row)
            await s.commit()
            await self.emit("step", step=StepOut.model_validate(row).model_dump(mode="json"))
            return row.id

    async def step_output(self, step_id: str, data: bytes) -> None:
        await self.emit("output", step_id=step_id, data=data.decode("utf-8", "replace"))

    async def step_finished(self, step_id: str, result: ToolResult) -> None:
        async with db.session() as s:
            row = await s.get_one(Step, step_id)
            row.output, row.ok = result.text[:MAX_STORED_OUTPUT], result.ok
            row.exit_code, row.duration_ms = result.exit_code, result.duration_ms
            await s.commit()
            await self.emit("step", step=StepOut.model_validate(row).model_dump(mode="json"))

    async def candidate(self, flag: str, source: str, accepted: bool = False) -> None:
        async with db.session() as s:
            row = await s.scalar(select(Flag).where(Flag.session_id == self.sid, Flag.value == flag))
            if row is None:
                row = Flag(session_id=self.sid, value=flag, source=source)
                s.add(row)
            row.accepted = row.accepted or accepted
            await s.commit()
            await self.emit("flag", flag=FlagOut.model_validate(row).model_dump(mode="json"))

    async def checkpoint(self, state: AgentState) -> None:
        async with db.session() as s:
            row = await s.get_one(Session, self.sid)
            row.agent_state = state.dump()
            await s.commit()

    async def status(self, status: str, **changes: Any) -> None:
        async with db.session() as s:
            row = await s.get(Session, self.sid)
            if row is None:
                return
            row.status = status
            for key, value in changes.items():
                setattr(row, key, value)
            await s.commit()
            await self.emit("session", session=SessionOut.model_validate(row).model_dump(mode="json"))


class Runner:
    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def running(self, sid: str) -> bool:
        return sid in self._tasks

    def start(self, sid: str, prompt: str | None, mode: str) -> None:
        """prompt=None resumes the last solve run."""
        if self.running(sid):
            raise RuntimeError("already running")
        task = services.spawn(self._guard(sid, prompt, mode))
        self._tasks[sid] = task
        task.add_done_callback(lambda _t: self._tasks.pop(sid, None))

    async def stop(self, sid: str) -> None:
        if task := self._tasks.get(sid):
            task.cancel()
            await asyncio.wait([task], timeout=20)

    async def _guard(self, sid: str, prompt: str | None, mode: str) -> None:
        sink = WebSink(sid)
        services.sandboxes.hold(sid, 1)
        try:
            await sink.status("running")
            await (self._chat(sid, sink) if mode == "chat" else self._solve(sid, sink, prompt))
        except asyncio.CancelledError:
            await asyncio.shield(sink.status("stopped"))
            raise
        except (LLMError, SandboxError) as exc:
            await sink.emit("error", message=str(exc))
            await sink.status("failed")
        except Exception:
            log.exception("agent run failed")
            await sink.emit("error", message="The run stopped because of an internal error. The backend log has details.")
            await sink.status("failed")
        finally:
            services.sandboxes.hold(sid, -1)

    async def _context(self, sid: str) -> tuple[Session, UserSettings, list[File]]:
        for _ in range(300):  # let triage finish first: its facts go into the prompt
            async with db.session() as s:
                session = await s.get_one(Session, sid)
                user = await s.get_one(User, session.user_id)
                files = list((await s.scalars(select(File).where(File.session_id == sid)
                                              .order_by(File.created_at))).all())
            if not any(f.status == "triaging" for f in files):
                break
            await asyncio.sleep(1)
        return session, UserSettings.model_validate(user.settings or {}), files

    async def _system(self, session: Session, settings: UserSettings, files: list[File], query: str,
                      solve: bool) -> str:
        notes = ""
        if services.kb and query:
            notes = services.kb.format(await services.kb.search(query, 3, session.category), limit=3500)
        targets = [f"{t.host}:{t.port}" + (f" (inside the sandbox use the name {t.alias}:{t.port})"
                                          if t.alias != t.host else "") for t in await services.targets(session.id)]
        return system_prompt(session.category, settings.flag_formats, targets, [describe_file(f) for f in files],
                             notes, solve)

    async def _chat(self, sid: str, sink: WebSink) -> None:
        session, settings, files = await self._context(sid)
        async with db.session() as s:
            history = list((await s.scalars(select(Message).where(Message.session_id == sid)
                                            .order_by(Message.created_at.desc()).limit(20))).all())[::-1]
        system = await self._system(session, settings, files, history[-1].content if history else "", solve=False)
        messages = [{"role": "system", "content": system},
                    *({"role": m.role, "content": m.content[:8000]} for m in history if m.role != "system")]
        text = ""
        async for piece in services.llm(settings.model_profile).stream(messages):
            if isinstance(piece, Completion):
                text = piece.text
            else:
                await sink.token(piece)
        await sink.message(text or "The model gave an empty answer. Try again or choose another model.")
        await sink.status("solved" if session.flag else "idle")

    async def _solve(self, sid: str, sink: WebSink, prompt: str | None) -> None:
        session, settings, files = await self._context(sid)
        state = AgentState.load(session.agent_state) if session.agent_state else AgentState(
            evidence=FlagEvidence(list(settings.flag_formats)))
        if state.evidence.formats != settings.flag_formats:
            state.evidence = FlagEvidence(list(settings.flag_formats), state.evidence.verified, state.evidence.authored)
        for file in files:  # triage ran real tools, so its output counts as evidence
            source = f"triage of {file.name}"
            for flag in state.evidence.observe(json.dumps(file.triage or {}, ensure_ascii=False), source):
                await sink.candidate(flag, source)
        query = f"{session.category} {session.title} {prompt or ''} " + " ".join(
            (f.triage or {}).get("type", "")[:80] for f in files)
        system = {"role": "system", "content": await self._system(session, settings, files, query, solve=True)}
        state.messages = [system, *state.messages[1:]]
        if prompt is not None:
            state.strategy = StrategyTracker()  # new information from the user reopens old ideas
            state.messages.append({"role": "user", "content": prompt})
        elif len(state.messages) == 1:
            state.messages.append({"role": "user", "content": f"Solve this challenge: {session.title}"})
        else:
            state.messages.append({"role": "user", "content": "Continue from where you stopped."})
        await sink.checkpoint(state)

        toolbox = Toolbox(SessionSandbox(services.sandboxes, sid), services.kb, session.category,
                          settings.command_timeout)
        llm = services.llm(settings.model_profile)
        outcome = await Agent(llm, toolbox, sink, settings.max_steps).run(state)
        await sink.checkpoint(state)
        await self._finish(sid, sink, state, outcome)

    async def _finish(self, sid: str, sink: WebSink, state: AgentState, outcome: Outcome) -> None:
        if outcome.status == "solved" and outcome.flag:
            await sink.candidate(outcome.flag, state.evidence.verified[outcome.flag], accepted=True)
            await sink.status("solved", flag=outcome.flag, solved_at=now())
            await make_writeup(sid, outcome.vulnerability)
            await sink.emit("writeup")
        elif outcome.status == "max_steps":
            await sink.emit("error", message="The step limit is reached. Press Resume to continue, or add a hint.")
            await sink.status("stopped")
        else:
            await sink.status("idle")


async def make_writeup(sid: str, vulnerability: str = "", use_model: bool = True) -> str:
    async with db.session() as s:
        session = await s.get_one(Session, sid)
        user = await s.get_one(User, session.user_id)
        steps = list((await s.scalars(select(Step).where(Step.session_id == sid).order_by(Step.created_at))).all())
        files = list((await s.scalars(select(File).where(File.session_id == sid))).all())
    if not vulnerability:
        vulnerability = next((str(st.args.get("vulnerability") or "") for st in reversed(steps)
                              if st.tool == "submit_flag"), "")
    sections = None
    if use_model and steps:
        profile = UserSettings.model_validate(user.settings or {}).model_profile
        sections = await writeup.model_sections(services.llm(profile), session.title, session.category, steps)
    text = writeup.build(title=session.title, category=session.category, flag=session.flag,
                         vulnerability=vulnerability, files=files, steps=steps, sections=sections, when=now(),
                         targets=[f"{t.host}:{t.port}" for t in await services.targets(sid)])
    async with db.session() as s:
        (await s.get_one(Session, sid)).writeup = text
        await s.commit()
    return text


runner = Runner()
