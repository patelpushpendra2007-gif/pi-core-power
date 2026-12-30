"""Health, knowledge base search, and the statistics dashboard."""
from __future__ import annotations

from collections import Counter
from datetime import timedelta
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Query
from sqlalchemy import func, select

from ..models import CATEGORIES, Command, Session, Step, now
from ..schemas import SessionOut
from ..security import DB, CurrentUser
from ..services import services

router = APIRouter(prefix="/api", tags=["misc"])


@router.get("/health")
async def health() -> dict[str, Any]:
    """Cheap liveness check, used by Docker."""
    return {"status": "ok"}


@router.get("/status")
async def status(_: CurrentUser) -> dict[str, Any]:
    profile = services.llm_config.get(None)
    try:
        response = await services.http.get(f"{profile.base_url}/models", timeout=4,
                                           headers={"Authorization": f"Bearer {profile.api_key}"} if profile.api_key else {})
        names = [m.get("id") for m in response.json().get("data") or []]
        llm = {"ok": response.status_code < 400, "installed": profile.model in names or f"{profile.model}:latest" in names}
    except (httpx.HTTPError, ValueError, AttributeError):
        llm = {"ok": False, "installed": False}
    kb = services.kb
    return {"llm": {**llm, "profile": profile.label, "model": profile.model},
            "sandbox": await services.sandboxes.driver.health(),
            "knowledge": {"ok": bool(kb), "chunks": kb.count() if kb else 0,
                          "embedder": kb.embedder.id if kb else None, "semantic": bool(kb and kb.embedder.semantic)}}


@router.get("/knowledge")
async def knowledge(_: CurrentUser, q: Annotated[str, Query(min_length=2, max_length=500)],
                    category: str | None = None) -> list[dict[str, Any]]:
    return [vars(h) for h in await services.kb.search(q, 8, category)] if services.kb else []


@router.get("/stats")
async def stats(user: CurrentUser, db: DB) -> dict[str, Any]:
    sessions = list((await db.scalars(select(Session).where(Session.user_id == user.id)
                                      .order_by(Session.created_at.desc()))).all())
    solved = [s for s in sessions if s.solved_at]
    total, won = Counter(s.category for s in sessions), Counter(s.category for s in solved)
    steps = await db.scalar(select(func.count()).select_from(Step).join(Session, Step.session_id == Session.id)
                            .where(Session.user_id == user.id, Session.solved_at.is_not(None))) or 0
    commands = await db.scalar(select(func.count()).select_from(Command).where(Command.user_id == user.id)) or 0
    today = now().date()
    per_day = Counter(s.solved_at.date() for s in solved if s.solved_at)
    minutes = [(s.solved_at - s.created_at).total_seconds() / 60 for s in solved if s.solved_at]
    return {
        "sessions": len(sessions), "solved": len(solved), "commands": commands,
        "avg_steps": round(steps / len(solved), 1) if solved else None,
        "median_minutes": round(sorted(minutes)[len(minutes) // 2], 1) if minutes else None,
        "categories": [{"category": c, "total": total[c], "solved": won[c]} for c in CATEGORIES],
        "daily": [{"date": str(d), "solved": per_day[d]} for d in (today - timedelta(days=n) for n in range(29, -1, -1))],
        "recent": [SessionOut.model_validate(s).model_dump(mode="json") for s in sessions[:50]],
    }
