"""ChromaDB-backed long-term semantic memory with SQLite vector fallback and explicit consent flow."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
from pathlib import Path
from typing import Any
from uuid import uuid4

from pcp.core.types import MemoryItem, MemoryProposal, utc_now_iso

logger = logging.getLogger(__name__)


def embed_text_local(text: str, dim: int = 384) -> list[float]:
    """Zero-network deterministic 384-d word + trigram hashed embedding."""
    vec = [0.0] * dim
    lowered = (text or "").lower().strip()
    words = re.findall(r"\w+", lowered, flags=re.UNICODE)
    features: list[tuple[str, float]] = []
    for w in words:
        features.append((f"w:{w}", 2.0))
        if len(w) >= 3:
            for i in range(len(w) - 2):
                features.append((f"tri:{w[i:i+3]}", 0.7))
    for i in range(len(words) - 1):
        features.append((f"bi:{words[i]}_{words[i+1]}", 1.5))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _make_chroma_collection(chroma_dir: Path, collection_name: str) -> Any:
    """Lazily initialize ChromaDB PersistentClient; raises if native bindings are unavailable."""
    import chromadb
    from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

    class _LocalChromaEF(EmbeddingFunction[Documents]):
        def __init__(self) -> None:
            pass

        @staticmethod
        def name() -> str:
            return "pcp_local_semantic_v1"

        def get_config(self) -> dict[str, Any]:
            return {}

        @staticmethod
        def build_from_config(config: dict[str, Any]) -> "_LocalChromaEF":
            return _LocalChromaEF()

        def __call__(self, input: Documents) -> Embeddings:
            return [embed_text_local(t) for t in input]

    client = chromadb.PersistentClient(path=str(chroma_dir))
    return client.get_or_create_collection(
        name=collection_name,
        embedding_function=_LocalChromaEF(),
        metadata={"hnsw:space": "cosine"},
    )


class LongTermMemory:
    """Stores consent-approved user preferences and long-term facts in ChromaDB (with SQLite vector fallback)."""

    def __init__(
        self,
        chroma_dir: str | Path,
        state_db_path: str | Path,
        collection_name: str = "pcp_long_term_memory",
    ) -> None:
        self.chroma_dir = Path(chroma_dir)
        self.chroma_dir.mkdir(parents=True, exist_ok=True)
        self.state_db_path = Path(state_db_path)
        self.state_db_path.parent.mkdir(parents=True, exist_ok=True)
        self.collection_name = collection_name

        self._collection: Any = None
        self.backend_name: str = "chromadb"
        try:
            self._collection = _make_chroma_collection(self.chroma_dir, self.collection_name)
        except Exception as exc:
            self.backend_name = "sqlite_vector_fallback"
            logger.warning("ChromaDB unavailable; using SQLite vector memory: %s", exc)

        self._init_consent_tables()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.state_db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_consent_tables(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memory_proposals (
                    proposal_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    category TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    prompt_text TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS memory_consent_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    memory_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    consent_type TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS long_term_vectors (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    category TEXT NOT NULL,
                    consent_type TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    extra_json TEXT NOT NULL,
                    embedding_json TEXT NOT NULL
                );
                """
            )

    def create_proposal(
        self,
        user_id: str,
        content: str,
        category: str = "preference",
        reason: str = "",
        prompt_text: str = "",
    ) -> MemoryProposal:
        """Queue a memory candidate awaiting user permission before persisting."""
        proposal_id = str(uuid4())[:12]
        if not prompt_text:
            prompt_text = f'Should I remember this preference for future chats? "{content}"'
        proposal = MemoryProposal(
            proposal_id=proposal_id,
            user_id=user_id,
            content=content,
            category=category,
            reason=reason,
            prompt_text=prompt_text,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memory_proposals (proposal_id, user_id, content, category, reason, prompt_text, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (proposal.proposal_id, user_id, content, category, reason, prompt_text, utc_now_iso()),
            )
        return proposal

    def list_pending_proposals(self, user_id: str = "default") -> list[MemoryProposal]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT proposal_id, user_id, content, category, reason, prompt_text FROM memory_proposals WHERE user_id = ? AND status = 'pending' ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
        return [MemoryProposal(**dict(row)) for row in rows]

    def approve_proposal(self, proposal_id: str) -> MemoryItem | None:
        """Approve a pending memory proposal and persist it."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM memory_proposals WHERE proposal_id = ? AND status = 'pending'",
                (proposal_id,),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE memory_proposals SET status = 'approved' WHERE proposal_id = ?",
                (proposal_id,),
            )

        return self.save_memory(
            user_id=str(row["user_id"]),
            content=str(row["content"]),
            category=str(row["category"]),
            consent_type="approved_prompt",
            metadata={"proposal_id": proposal_id, "reason": str(row["reason"])},
        )

    def reject_proposal(self, proposal_id: str) -> bool:
        """Reject a pending memory proposal so it is never stored."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM memory_proposals WHERE proposal_id = ? AND status = 'pending'",
                (proposal_id,),
            ).fetchone()
            if row is None:
                return False
            conn.execute(
                "UPDATE memory_proposals SET status = 'rejected' WHERE proposal_id = ?",
                (proposal_id,),
            )
            conn.execute(
                """
                INSERT INTO memory_consent_log (memory_id, user_id, content, decision, consent_type, timestamp)
                VALUES (?, ?, ?, 'rejected', 'prompt_declined', ?)
                """,
                (proposal_id, str(row["user_id"]), str(row["content"]), utc_now_iso()),
            )
        return True

    def save_memory(
        self,
        user_id: str,
        content: str,
        category: str = "preference",
        consent_type: str = "explicit",
        metadata: dict[str, Any] | None = None,
    ) -> MemoryItem:
        """Persist a consent-verified memory into ChromaDB (or SQLite fallback)."""
        mem_id = str(uuid4())
        created_at = utc_now_iso()
        extra = metadata or {}
        extra_json = json.dumps(extra, ensure_ascii=False)

        if self._collection is not None:
            self._collection.upsert(
                ids=[mem_id],
                documents=[content],
                metadatas=[
                    {
                        "user_id": user_id,
                        "category": category,
                        "consent_type": consent_type,
                        "created_at": created_at,
                        "extra_json": extra_json,
                    }
                ],
            )
        else:
            emb = embed_text_local(content)
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO long_term_vectors
                    (id, user_id, content, category, consent_type, created_at, extra_json, embedding_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (mem_id, user_id, content, category, consent_type, created_at, extra_json, json.dumps(emb)),
                )

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memory_consent_log (memory_id, user_id, content, decision, consent_type, timestamp)
                VALUES (?, ?, ?, 'approved', ?, ?)
                """,
                (mem_id, user_id, content, consent_type, created_at),
            )
        return MemoryItem(
            id=mem_id,
            user_id=user_id,
            content=content,
            category=category,
            consent_type=consent_type,  # type: ignore[arg-type]
            created_at=created_at,
            metadata=extra,
        )

    def search(self, query: str, user_id: str = "default", top_k: int = 5) -> list[MemoryItem]:
        """Retrieve semantically relevant approved memories for the user."""
        if self._collection is not None:
            total = self._collection.count()
            if total == 0:
                return []
            res = self._collection.query(
                query_texts=[query],
                n_results=min(top_k, total),
                where={"user_id": user_id},
            )
            ids = (res.get("ids") or [[]])[0]
            docs = (res.get("documents") or [[]])[0]
            metas = (res.get("metadatas") or [[]])[0]
            dists = (res.get("distances") or [[]])[0]

            items: list[MemoryItem] = []
            for idx, mem_id in enumerate(ids):
                meta = metas[idx] if idx < len(metas) and metas[idx] else {}
                dist = dists[idx] if idx < len(dists) else None
                score = max(0.0, 1.0 - float(dist)) if dist is not None else None
                items.append(
                    MemoryItem(
                        id=mem_id,
                        user_id=str(meta.get("user_id", user_id)),
                        content=str(docs[idx]),
                        category=str(meta.get("category", "preference")),
                        consent_type=str(meta.get("consent_type", "explicit")),  # type: ignore[arg-type]
                        created_at=str(meta.get("created_at", "")),
                        score=round(score, 4) if score is not None else None,
                        metadata=json.loads(str(meta.get("extra_json", "{}"))),
                    )
                )
            return items

        q_vec = embed_text_local(query)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM long_term_vectors WHERE user_id = ?",
                (user_id,),
            ).fetchall()
        scored: list[tuple[float, MemoryItem]] = []
        for row in rows:
            emb = json.loads(str(row["embedding_json"]))
            sim = sum(a * b for a, b in zip(q_vec, emb))
            scored.append(
                (
                    sim,
                    MemoryItem(
                        id=str(row["id"]),
                        user_id=str(row["user_id"]),
                        content=str(row["content"]),
                        category=str(row["category"]),
                        consent_type=str(row["consent_type"]),  # type: ignore[arg-type]
                        created_at=str(row["created_at"]),
                        score=round(sim, 4),
                        metadata=json.loads(str(row["extra_json"] or "{}")),
                    ),
                )
            )
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in scored[:top_k]]

    def list_memories(self, user_id: str = "default") -> list[MemoryItem]:
        """List all persisted memories for a user."""
        if self._collection is not None:
            res = self._collection.get(where={"user_id": user_id})
            ids = res.get("ids") or []
            docs = res.get("documents") or []
            metas = res.get("metadatas") or []
            items: list[MemoryItem] = []
            for idx, mem_id in enumerate(ids):
                meta = metas[idx] if idx < len(metas) and metas[idx] else {}
                items.append(
                    MemoryItem(
                        id=mem_id,
                        user_id=str(meta.get("user_id", user_id)),
                        content=str(docs[idx]),
                        category=str(meta.get("category", "preference")),
                        consent_type=str(meta.get("consent_type", "explicit")),  # type: ignore[arg-type]
                        created_at=str(meta.get("created_at", "")),
                        metadata=json.loads(str(meta.get("extra_json", "{}"))),
                    )
                )
            items.sort(key=lambda item: item.created_at, reverse=True)
            return items

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM long_term_vectors WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
        return [
            MemoryItem(
                id=str(r["id"]),
                user_id=str(r["user_id"]),
                content=str(r["content"]),
                category=str(r["category"]),
                consent_type=str(r["consent_type"]),  # type: ignore[arg-type]
                created_at=str(r["created_at"]),
                metadata=json.loads(str(r["extra_json"] or "{}")),
            )
            for r in rows
        ]

    def delete_memory(self, memory_id: str) -> bool:
        """Delete a stored long-term memory entry by ID."""
        if self._collection is not None:
            existing = self._collection.get(ids=[memory_id])
            if not existing.get("ids"):
                return False
            self._collection.delete(ids=[memory_id])
            return True

        with self._connect() as conn:
            cur = conn.execute("DELETE FROM long_term_vectors WHERE id = ?", (memory_id,))
            return cur.rowcount > 0
