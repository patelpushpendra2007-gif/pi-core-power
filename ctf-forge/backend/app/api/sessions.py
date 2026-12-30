from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import func, select

from ..agent.runner import make_writeup, runner
from ..agent.writeup import to_pdf
from ..models import Command, File, Flag, Message, Session, Step, Target
from ..sandbox.base import SandboxError
from ..sandbox.targets import is_ip, parse, resolve
from ..schemas import (
    CommandOut,
    FileOut,
    FlagOut,
    MessageOut,
    Prompt,
    SessionDetail,
    SessionIn,
    SessionOut,
    SessionPatch,
    StepOut,
    TargetIn,
    TargetOut,
    UserSettings,
)
from ..security import DB, CurrentUser, OwnSession
from ..services import services

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


async def add_target(db: DB, sid: str, address: str) -> Target:
    """Validate, resolve and pin one host:port. Raises SandboxError."""
    host, port = parse(address)
    existing = (await db.scalars(select(Target).where(Target.session_id == sid))).all()
    if any(t.host == host and t.port == port for t in existing):
        raise SandboxError("That target is already on the list.")
    if len(existing) >= services.settings.max_targets:
        raise SandboxError(f"A session can have at most {services.settings.max_targets} targets.")
    # The relay answers to a name, so a bare IP gets one.
    alias = next((t.alias for t in existing if t.host == host), None) or (
        f"target-{len({t.host for t in existing}) + 1}" if is_ip(host) else host)
    denied = [] if services.settings.allow_docker_targets else await services.sandboxes.driver.docker_subnets()
    resolved = await resolve(host, port, denied, alias)
    row = Target(session_id=sid, host=host, port=port, ip=resolved.ip, alias=alias)
    db.add(row)
    await db.commit()
    return row


@router.get("")
async def list_sessions(user: CurrentUser, db: DB) -> list[SessionOut]:
    rows = await db.scalars(select(Session).where(Session.user_id == user.id).order_by(Session.updated_at.desc()))
    return [SessionOut.model_validate(r) for r in rows]


@router.post("", status_code=201)
async def create_session(body: SessionIn, user: CurrentUser, db: DB) -> SessionOut:
    if user.disclaimer_at is None:
        raise HTTPException(403, "Accept the authorized-use notice first.")
    row = Session(user_id=user.id, title=body.title.strip(), category=body.category)
    db.add(row)
    await db.commit()
    for address in UserSettings.model_validate(user.settings or {}).default_targets:
        try:
            await add_target(db, row.id, address)
        except SandboxError:
            continue  # an unreachable default must not stop the user from working
    return SessionOut.model_validate(row)


@router.get("/{session_id}")
async def get_session(session: OwnSession, db: DB) -> SessionDetail:
    async def rows(model, order=None):  # type: ignore[no-untyped-def]
        return (await db.scalars(select(model).where(model.session_id == session.id)
                                 .order_by(order or model.created_at))).all()

    try:
        running = await services.sandboxes.driver.is_running(session.id)
    except Exception:
        running = False
    return SessionDetail(
        session=SessionOut.model_validate(session),
        messages=[MessageOut.model_validate(r) for r in await rows(Message)],
        steps=[StepOut.model_validate(r) for r in await rows(Step)],
        files=[FileOut.model_validate(r) for r in await rows(File)],
        flags=[FlagOut.model_validate(r) for r in await rows(Flag)],
        targets=[TargetOut.model_validate(r) for r in await rows(Target)],
        has_writeup=bool(session.writeup), can_resume=bool(session.agent_state) and session.status != "solved",
        sandbox_running=running)


@router.patch("/{session_id}")
async def edit_session(body: SessionPatch, session: OwnSession, db: DB) -> SessionOut:
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(session, key, value)
    await db.commit()
    return SessionOut.model_validate(session)


@router.delete("/{session_id}", status_code=204)
async def delete_session(session: OwnSession, db: DB) -> None:
    await runner.stop(session.id)
    try:
        await services.sandboxes.destroy(session.id, purge=True)
    except Exception as exc:
        raise HTTPException(503, "The sandbox could not be removed, so the session was kept. Try again.") from exc
    await db.delete(session)
    await db.commit()
    services.storage.delete_session(session.id)


# --- agent ---------------------------------------------------------------------
@router.post("/{session_id}/messages", status_code=202)
async def send(body: Prompt, session: OwnSession, db: DB) -> MessageOut:
    if runner.running(session.id):
        raise HTTPException(409, "The agent is still working. Stop it first.")
    row = Message(session_id=session.id, role="user", content=body.content)
    db.add(row)
    await db.commit()
    runner.start(session.id, body.content, body.mode)
    return MessageOut.model_validate(row)


@router.post("/{session_id}/stop", status_code=204)
async def stop(session: OwnSession) -> None:
    await runner.stop(session.id)


@router.post("/{session_id}/resume", status_code=202)
async def resume(session: OwnSession) -> dict[str, bool]:
    if runner.running(session.id):
        raise HTTPException(409, "The agent is already working.")
    if not session.agent_state:
        raise HTTPException(409, "There is nothing to resume yet.")
    runner.start(session.id, None, "solve")
    return {"started": True}


# --- sandbox -------------------------------------------------------------------
@router.post("/{session_id}/reset", status_code=204)
async def reset(session: OwnSession) -> None:
    """A new sandbox with only the original uploads in it."""
    await runner.stop(session.id)
    await services.sandboxes.destroy(session.id, purge=True)


@router.get("/{session_id}/commands")
async def commands(session: OwnSession, db: DB, limit: Annotated[int, Query(ge=1, le=500)] = 200) -> list[CommandOut]:
    rows = await db.scalars(select(Command).where(Command.session_id == session.id)
                            .order_by(Command.created_at.desc()).limit(limit))
    return [CommandOut.model_validate(r) for r in rows]


@router.post("/{session_id}/targets", status_code=201)
async def allow_target(body: TargetIn, session: OwnSession, db: DB) -> TargetOut:
    try:
        row = await add_target(db, session.id, body.address)
    except SandboxError as exc:
        raise HTTPException(422, str(exc)) from exc
    await services.sandboxes.apply_targets(session.id, await services.targets(session.id))
    return TargetOut.model_validate(row)


@router.delete("/{session_id}/targets/{target_id}", status_code=204)
async def remove_target(target_id: str, session: OwnSession, db: DB) -> None:
    row = await db.get(Target, target_id)
    if row is None or row.session_id != session.id:
        raise HTTPException(404, "Target not found.")
    await db.delete(row)
    await db.commit()
    await services.sandboxes.apply_targets(session.id, await services.targets(session.id))


# --- writeup -------------------------------------------------------------------
@router.get("/{session_id}/writeup")
async def export_writeup(session: OwnSession, db: DB, format: Annotated[str, Query(pattern="^(md|pdf)$")] = "md",
                         refresh: bool = False) -> Response:
    text = session.writeup
    if refresh or not text:
        if not await db.scalar(select(func.count()).select_from(Step).where(Step.session_id == session.id)):
            raise HTTPException(409, "There are no steps to write about yet.")
        text = await make_writeup(session.id)
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", session.title).strip("-")[:60] or "writeup"
    body, kind = (to_pdf(text), "application/pdf") if format == "pdf" else (text.encode(), "text/markdown; charset=utf-8")
    return Response(body, media_type=kind, headers={"Content-Disposition": f'attachment; filename="{name}.{format}"'})
