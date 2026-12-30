"""The knowledge base: ChromaDB on disk, vector search plus a keyword re-rank."""
from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

from .chunk import chunk_markdown, front_matter
from .embed import Embedder, words

log = logging.getLogger("forge.rag")


@dataclass
class Hit:
    text: str
    title: str
    heading: str
    source: str
    category: str
    license: str
    score: float


class KnowledgeStore:
    def __init__(self, path: Path, embedder: Embedder) -> None:
        self.embedder = embedder
        path.mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(str(path), settings=ChromaSettings(anonymized_telemetry=False))
        self.collection = client.get_or_create_collection(
            f"ctf-{embedder.id}", metadata={"hnsw:space": "cosine"}, embedding_function=None)
        self._lock = asyncio.Lock()

    def count(self) -> int:
        return self.collection.count()

    def ingest_text(self, source: str, text: str, defaults: dict[str, Any] | None = None) -> int:
        """Index one document. Unchanged documents are skipped, changed ones replaced."""
        meta, body = front_matter(text)
        meta = {**(defaults or {}), **meta}
        digest = hashlib.sha256((source + text).encode()).hexdigest()[:24]
        if self.collection.get(where={"digest": digest}, limit=1)["ids"]:
            return 0
        self.collection.delete(where={"source": source})
        title = str(meta.get("title") or Path(source).stem)
        chunks = chunk_markdown(body)
        if not chunks:
            return 0
        texts = [f"{title} > {c.heading}\n{c.text}" for c in chunks]
        shared = {"digest": digest, "source": source, "title": title, "category": str(meta.get("category", "misc")),
                  "license": str(meta.get("license", "unknown"))}
        for i in range(0, len(chunks), 64):
            part = range(i, min(i + 64, len(chunks)))
            self.collection.add(ids=[f"{digest}-{n}" for n in part], documents=[chunks[n].text for n in part],
                                embeddings=self.embedder.documents(texts[i:i + 64]),  # type: ignore[arg-type]
                                metadatas=[{**shared, "heading": chunks[n].heading} for n in part])
        return len(chunks)

    def ingest_dir(self, root: Path) -> int:
        """Index every Markdown file under root; forget files that are gone."""
        total, present = 0, set()
        for path in sorted(root.rglob("*.md")):
            source = f"kb/{path.relative_to(root)}"
            present.add(source)
            total += self.ingest_text(source, path.read_text("utf-8", "replace"))
        rows = self.collection.get(include=["metadatas"])["metadatas"] or []
        for stale in {str(m["source"]) for m in rows if str(m["source"]).startswith("kb/")} - present:
            self.collection.delete(where={"source": stale})
        return total

    def _search(self, query: str, k: int, category: str | None) -> list[Hit]:
        if not self.count():
            return []
        found = self.collection.query(query_embeddings=[self.embedder.query(query)],  # type: ignore[arg-type]
                                      n_results=min(max(k * 6, 20), self.count()))
        wanted, hits = set(words(query)), []
        for text, meta, distance in zip((found["documents"] or [[]])[0], (found["metadatas"] or [[]])[0],
                                        (found["distances"] or [[]])[0], strict=True):
            have = set(words(f"{meta['title']} {meta['heading']} {text}"))
            keyword = len(wanted & have) / max(1, len(wanted))
            score = 0.65 * (1 - distance) + 0.35 * keyword + (0.05 if category and meta["category"] == category else 0)
            hits.append(Hit(text, str(meta["title"]), str(meta["heading"]), str(meta["source"]), str(meta["category"]),
                            str(meta["license"]), round(score, 4)))
        return sorted(hits, key=lambda h: -h.score)[:k]

    async def search(self, query: str, k: int = 4, category: str | None = None) -> list[Hit]:
        async with self._lock:
            return await asyncio.to_thread(self._search, query[:2000], k, category)

    async def ingest(self, root: Path) -> int:
        async with self._lock:
            return await asyncio.to_thread(self.ingest_dir, root)

    def format(self, hits: list[Hit], limit: int = 5000) -> str:
        out = ""
        for hit in hits:
            entry = f"### {hit.title} > {hit.heading}\n{hit.text}\n(source: {hit.source})\n\n"
            if len(out) + len(entry) > limit:
                break
            out += entry
        return out.strip()
