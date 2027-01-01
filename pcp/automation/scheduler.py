"""SQLite-backed one-off and cron task scheduler for PCP 6.1."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

_FIELD_BOUNDS = (
    (0, 59),  # minute
    (0, 23),  # hour
    (1, 31),  # day of month
    (1, 12),  # month
    (0, 6),   # day of week (0 = Sunday, 6 = Saturday)
)


def parse_cron_expression(expr: str) -> tuple[frozenset[int], ...]:
    """Validate and parse a standard 5-field cron expression."""
    raw = (expr or "").strip()
    if "?" in raw:
        raise ValueError("Cron expression does not support '?'.")
    parts = raw.split()
    if len(parts) != 5:
        raise ValueError("Cron expression must have exactly 5 fields (minute hour day month weekday).")

    parsed: list[frozenset[int]] = []
    for part, (low, high) in zip(parts, _FIELD_BOUNDS, strict=True):
        values: set[int] = set()
        for segment in part.split(","):
            seg = segment.strip()
            if not seg:
                raise ValueError(f"Empty token in cron field '{part}'.")
            step = 1
            if "/" in seg:
                base, step_str = seg.split("/", 1)
                if not step_str.isdigit() or int(step_str) <= 0:
                    raise ValueError(f"Invalid cron step '{step_str}'.")
                step = int(step_str)
            else:
                base = seg
            if base == "*":
                start, end = low, high
            elif "-" in base:
                s_str, e_str = base.split("-", 1)
                if not (s_str.isdigit() and e_str.isdigit()):
                    raise ValueError(f"Invalid cron range '{base}'.")
                start, end = int(s_str), int(e_str)
                if start > end or start < low or end > high:
                    raise ValueError(f"Cron range '{base}' out of bounds [{low}, {high}].")
            else:
                if not base.isdigit():
                    raise ValueError(f"Invalid cron value '{base}'.")
                val = int(base)
                if val < low or val > high:
                    raise ValueError(f"Cron value '{val}' out of bounds [{low}, {high}].")
                start = val
                end = high if "/" in seg else val
            for candidate in range(start, end + 1, step):
                values.add(candidate)
        if not values:
            raise ValueError(f"Cron field '{part}' matched no values.")
        parsed.append(frozenset(values))
    return tuple(parsed)


def next_cron_run(expr: str, after: datetime | None = None) -> datetime:
    """Compute the next UTC datetime matching a 5-field cron expression."""
    minutes, hours, doms, months, dows = parse_cron_expression(expr)
    base = (after or datetime.now(timezone.utc)).astimezone(timezone.utc)
    candidate = base.replace(second=0, microsecond=0) + timedelta(minutes=1)
    # Search up to 366 days ahead
    for _ in range(366 * 24 * 60):
        # Python weekday(): Monday=0..Sunday=6 -> cron Sunday=0..Saturday=6
        cron_dow = (candidate.weekday() + 1) % 7
        if (
            candidate.month in months
            and candidate.day in doms
            and cron_dow in dows
            and candidate.hour in hours
            and candidate.minute in minutes
        ):
            return candidate
        candidate += timedelta(minutes=1)
    raise ValueError(f"Cron expression '{expr}' has no upcoming run within 1 year.")


def _parse_iso_utc(raw: str) -> datetime:
    text = (raw or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class TaskScheduler:
    """SQLite-backed scheduler for one-off reminders and recurring cron tasks."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scheduled_tasks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    schedule_type TEXT NOT NULL,
                    fire_time TEXT DEFAULT '',
                    cron_expression TEXT DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'active',
                    next_run_at TEXT NOT NULL,
                    last_run_at TEXT DEFAULT '',
                    last_status TEXT DEFAULT '',
                    last_output TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
            existing = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(scheduled_tasks)").fetchall()
            }
            if "last_status" not in existing:
                conn.execute("ALTER TABLE scheduled_tasks ADD COLUMN last_status TEXT DEFAULT ''")
            if "last_output" not in existing:
                conn.execute("ALTER TABLE scheduled_tasks ADD COLUMN last_output TEXT DEFAULT ''")
            conn.commit()

    def create(
        self,
        *,
        title: str,
        prompt: str,
        schedule_type: str,
        fire_time: str = "",
        cron_expression: str = "",
    ) -> dict[str, Any]:
        clean_title = (title or "").strip()[:120]
        clean_prompt = (prompt or "").strip()[:4000]
        if not clean_title or not clean_prompt:
            raise ValueError("Both 'title' and 'prompt' are required.")

        kind = (schedule_type or "").strip().lower()
        now = datetime.now(timezone.utc)
        if kind == "one_off":
            if not fire_time.strip():
                raise ValueError("'fire_time' (ISO-8601) is required for one_off tasks.")
            next_dt = _parse_iso_utc(fire_time)
            clean_fire = next_dt.isoformat()
            clean_cron = ""
        elif kind == "cron":
            if not cron_expression.strip():
                raise ValueError("'cron_expression' is required for cron tasks.")
            next_dt = next_cron_run(cron_expression, after=now)
            clean_fire = ""
            clean_cron = cron_expression.strip()
        else:
            raise ValueError("schedule_type must be 'one_off' or 'cron'.")

        task_id = f"job-{uuid4().hex[:10]}"
        created_at = now.isoformat()
        next_run_iso = next_dt.isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO scheduled_tasks
                (id, title, prompt, schedule_type, fire_time, cron_expression, state, next_run_at, last_run_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'active', ?, '', ?)
                """,
                (task_id, clean_title, clean_prompt, kind, clean_fire, clean_cron, next_run_iso, created_at),
            )
            conn.commit()
        return self.get(task_id) or {}

    def list(self, state: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if state:
                rows = conn.execute(
                    "SELECT * FROM scheduled_tasks WHERE state = ? ORDER BY next_run_at ASC",
                    (state,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM scheduled_tasks ORDER BY created_at DESC"
                ).fetchall()
        return [dict(row) for row in rows]

    def get(self, task_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM scheduled_tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def set_state(self, task_id: str, state: str) -> dict[str, Any]:
        clean = (state or "").strip().lower()
        if clean not in {"active", "paused"}:
            raise ValueError("State must be 'active' or 'paused'.")
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE scheduled_tasks SET state = ? WHERE id = ?",
                (clean, task_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise ValueError(f"Scheduled task '{task_id}' not found.")
        return self.get(task_id) or {}

    def delete(self, task_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM scheduled_tasks WHERE id = ?", (task_id,))
            conn.commit()
            return cur.rowcount > 0

    def get_due(self, now: datetime | None = None) -> list[dict[str, Any]]:
        cutoff = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM scheduled_tasks WHERE state = 'active' AND next_run_at <= ? ORDER BY next_run_at ASC",
                (cutoff,),
            ).fetchall()
        return [dict(row) for row in rows]

    def mark_ran(
        self,
        task_id: str,
        ran_at: datetime | None = None,
        *,
        status: str = "completed",
        output: str = "",
    ) -> dict[str, Any] | None:
        task = self.get(task_id)
        if task is None:
            return None
        ts = (ran_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
        if task["schedule_type"] == "cron":
            next_iso = next_cron_run(task["cron_expression"], after=ts).isoformat()
            new_state = "active"
        else:
            next_iso = task["next_run_at"]
            new_state = "completed"
        clean_status = (status or "completed").strip()[:40]
        clean_output = (output or "").strip()[:4000]
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE scheduled_tasks
                SET state = ?, last_run_at = ?, next_run_at = ?, last_status = ?, last_output = ?
                WHERE id = ?
                """,
                (new_state, ts.isoformat(), next_iso, clean_status, clean_output, task_id),
            )
            conn.commit()
        return self.get(task_id)

    async def run_due(
        self,
        runner: Any,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Execute all currently due active tasks with ``await runner(task)`` and record outcomes."""
        executed: list[dict[str, Any]] = []
        run_ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        for task in self.get_due(now=run_ts):
            try:
                result = await runner(task)
                output = str(result or "")
                status = "completed"
            except Exception as exc:
                output = f"Error: {exc}"
                status = "failed"
            updated = self.mark_ran(task["id"], ran_at=run_ts, status=status, output=output)
            if updated is not None:
                executed.append(updated)
        return executed
