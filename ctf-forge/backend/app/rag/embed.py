"""Text embeddings: sentence-transformers, or a dependency-free fallback."""
from __future__ import annotations

import hashlib
import logging
import math
import re
from collections import Counter
from typing import Protocol

log = logging.getLogger("forge.rag")


class Embedder(Protocol):
    id: str  # goes into the collection name: vectors of different models never mix
    semantic: bool

    def documents(self, texts: list[str]) -> list[list[float]]: ...
    def query(self, text: str) -> list[float]: ...


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_]{2,}", text.lower())


class HashingEmbedder:
    """Hashed bag of words and word pairs. Finds shared keywords, not meaning."""

    id, semantic, DIM = "hashing-1024", False, 1024

    def _embed(self, text: str) -> list[float]:
        tokens = words(text)
        vector = [0.0] * self.DIM
        for term, n in Counter(tokens + [f"{a} {b}" for a, b in zip(tokens, tokens[1:], strict=False)]).items():
            digest = hashlib.blake2b(term.encode(), digest_size=8).digest()
            vector[int.from_bytes(digest[:4], "big") % self.DIM] += (1 if digest[4] & 1 else -1) * (1 + math.log(n))
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def query(self, text: str) -> list[float]:
        return self._embed(text)


class SentenceTransformerEmbedder:
    semantic = True

    def __init__(self, model: str) -> None:
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model, device="cpu")
        self.id = re.sub(r"[^a-zA-Z0-9]+", "-", model).strip("-").lower()[:40]
        # BGE models are trained with this instruction on the query side.
        self.prefix = "Represent this sentence for searching relevant passages: " if "bge" in model.lower() else ""

    def documents(self, texts: list[str]) -> list[list[float]]:
        return self.model.encode(texts, normalize_embeddings=True, batch_size=32).tolist()

    def query(self, text: str) -> list[float]:
        return self.model.encode([self.prefix + text], normalize_embeddings=True)[0].tolist()


def make_embedder(kind: str, model: str) -> Embedder:
    if kind in ("auto", "sentence-transformers"):
        try:
            return SentenceTransformerEmbedder(model)
        except Exception as exc:  # missing package, or the model cannot be downloaded
            if kind != "auto":
                raise
            log.warning("no embedding model (%s: %s); using keyword hashing", type(exc).__name__, str(exc)[:200])
    return HashingEmbedder()
