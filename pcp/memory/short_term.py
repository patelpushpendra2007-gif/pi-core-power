"""SQLite-backed short-term conversation memory with sliding token budget."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from pcp.core.types import Message, utc_now_iso


class ShortTermMemory:
    """Persists per-session conversation turns and rolling summaries in SQLite."""

    def __init__(self, db_path: str | Path, max_turns: int = 20, token_budget: int = 6000) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_turns = max_turns
        self.token_budget = token_budget
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    language TEXT NOT NULL DEFAULT 'en',
                    summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    language TEXT NOT NULL DEFAULT 'en',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    timestamp TEXT NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id, id);
                """
            )

    def ensure_session(self, session_id: str, user_id: str = "default", language: str = "en") -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            row = conn.execute("SELECT session_id FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO sessions (session_id, user_id, language, summary, created_at, updated_at) VALUES (?, ?, ?, '', ?, ?)",
                    (session_id, user_id, language, now, now),
                )
            else:
                conn.execute(
                    "UPDATE sessions SET updated_at = ? WHERE session_id = ?",
                    (now, session_id),
                )

    def set_session_language(self, session_id: str, language: str) -> None:
        self.ensure_session(session_id, language=language)
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET language = ?, updated_at = ? WHERE session_id = ?",
                (language, utc_now_iso(), session_id),
            )

    def get_session_language(self, session_id: str) -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT language FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            return str(row["language"]) if row else "en"

    def get_summary(self, session_id: str) -> str:
            with self._connect() as conn:
                row = conn.execute("SELECT summary FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            return str(row["summary"]) if row else ""

    def compact_session(self, session_id: str, user_id: str, summary: str, language: str = "en") -> None:
            self.ensure_session(session_id, user_id=user_id, language=language)
            with self._connect() as conn:
                conn.execute("DELETE FROM turns WHERE session_id = ?", (session_id,))
                conn.execute(
                    "UPDATE sessions SET summary = ?, updated_at = ? WHERE session_id = ?",
                    (summary.strip(), utc_now_iso(), session_id),
                )

    def add_message(self, session_id: str, message: Message, user_id: str = "default") -> None:
        self.ensure_session(session_id, user_id=user_id, language=message.language)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO turns (session_id, role, content, language, metadata_json, timestamp) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    message.role,
                    message.content,
                    message.language,
                    json.dumps(message.metadata, ensure_ascii=False),
                    message.timestamp,
                ),
            )
            conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE session_id = ?",
                (utc_now_iso(), session_id),
            )

    def get_recent_messages(
        self,
        session_id: str,
        max_turns: int | None = None,
        token_budget: int | None = None,
    ) -> list[Message]:
        limit = max_turns or self.max_turns
        budget = token_budget or self.token_budget

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content, language, metadata_json, timestamp FROM turns WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()

        selected: list[Message] = []
        used_tokens = 0
        for row in rows:
            content = str(row["content"])
            approx_tokens = max(1, len(content) // 4)
            if selected and used_tokens + approx_tokens > budget:
                break
            used_tokens += approx_tokens
            selected.append(
                Message(
                    role=str(row["role"]),  # type: ignore[arg-type]
                    content=content,
                    language=str(row["language"]),
                    metadata=json.loads(row["metadata_json"] or "{}"),
                    timestamp=str(row["timestamp"]),
                )
            )
        selected.reverse()
        return selected

    def clear_session(self, session_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM turns WHERE session_id = ?", (session_id,))
            conn.execute("UPDATE sessions SET summary = '', updated_at = ? WHERE session_id = ?", (utc_now_iso(), session_id))

    def list_sessions(self, user_id: str = "default") -> list[dict[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT session_id, user_id, language, created_at, updated_at FROM sessions WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
        return [dict(r) for r in rows]
