"""Named projects with isolated ChromaDB document collections."""

from __future__ import annotations

import io
import json
import logging
import re
import shutil
import sqlite3
import threading
from pathlib import Path, PureWindowsPath
from typing import Any
from uuid import uuid4

from pcp.config.loader import PCPConfig
from pcp.memory.long_term import _make_chroma_collection, embed_text_local

logger = logging.getLogger(__name__)

_SUPPORTED_SUFFIXES = {
    ".pdf", ".docx", ".txt", ".md", ".csv", ".py", ".js", ".jsx", ".ts", ".tsx",
    ".html", ".css", ".json", ".yaml", ".yml", ".java", ".go", ".rs", ".cs",
    ".cpp", ".h", ".sql", ".sh", ".toml", ".xml",
}
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_CHUNK_CHARS = 1400
_CHUNK_OVERLAP = 180


class ProjectManager:
    """Persists project metadata and indexes reference documents by project."""

    def __init__(self, config: PCPConfig) -> None:
        self.chroma_dir = config.resolve_path(config.settings.memory.chroma_dir)
        self.project_dir = config.resolve_path(Path(config.settings.system.data_dir) / "projects")
        self.project_dir.mkdir(parents=True, exist_ok=True)
        self.metadata_path = self.project_dir / "projects.json"
        self._lock = threading.RLock()
        self._collections: dict[str, Any] = {}
        self._projects = self._read_metadata()

    def list_projects(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._public_project(project) for project in self._projects.values()]

    def get_project(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            project = self._projects.get(project_id)
            if project is None:
                raise ValueError("Project was not found.")
            return self._public_project(project)

    def create_project(self, name: str, instructions: str = "") -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 100:
            raise ValueError("Project names must contain 1 to 100 characters.")
        if len(instructions) > 20_000:
            raise ValueError("Project instructions are limited to 20,000 characters.")
        with self._lock:
            if any(p["name"].casefold() == clean_name.casefold() for p in self._projects.values()):
                raise ValueError("A project with that name already exists.")
            project_id = uuid4().hex
            project = {
                "id": project_id,
                "name": clean_name,
                "instructions": instructions.strip(),
                "collection": f"pcp_proj_{project_id[:24]}",
                "documents": [],
                "created_at": _utc_now(),
            }
            self._projects[project_id] = project
            (self.project_dir / project_id / "documents").mkdir(parents=True, exist_ok=True)
            self._get_collection(project)
            self._save_metadata()
            return self._public_project(project)

    def update_instructions(self, project_id: str, instructions: str) -> dict[str, Any]:
        if len(instructions) > 20_000:
            raise ValueError("Project instructions are limited to 20,000 characters.")
        with self._lock:
            project = self._get(project_id)
            project["instructions"] = instructions.strip()
            self._save_metadata()
            return self._public_project(project)

    def ingest_file(self, project_id: str, filename: str, content: bytes) -> dict[str, Any]:
        if len(content) > _MAX_UPLOAD_BYTES:
            raise ValueError("Project reference files are limited to 10 MB.")
        safe_name = _safe_filename(filename)
        suffix = Path(safe_name).suffix.casefold()
        if suffix not in _SUPPORTED_SUFFIXES:
            raise ValueError(f"Unsupported project reference file type: {suffix or '(none)'}")
        text = _extract_text(safe_name, content)
        if not text.strip():
            raise ValueError("The uploaded reference file contains no extractable text.")

        with self._lock:
            project = self._get(project_id)
            document_id = uuid4().hex
            target = self.project_dir / project_id / "documents" / f"{document_id}_{safe_name}"
            chunks = _split_chunks(text)
            collection = self._get_collection(project)
            previous = collection.get(where={"source_name": safe_name})
            previous_ids = previous.get("ids") or []
            if previous_ids:
                collection.delete(ids=previous_ids)
            for old_document in project["documents"]:
                if old_document["name"] == safe_name:
                    old_file = self.project_dir / project_id / "documents" / (
                        f"{old_document['id']}_{safe_name}"
                    )
                    if old_file.exists():
                        old_file.unlink()
            target.write_bytes(content)
            ids = [f"{document_id}_{index}" for index in range(len(chunks))]
            collection.upsert(
                ids=ids,
                documents=chunks,
                metadatas=[
                    {
                        "source_name": safe_name,
                        "document_id": document_id,
                        "chunk_index": index,
                    }
                    for index in range(len(chunks))
                ],
            )
            project["documents"] = [doc for doc in project["documents"] if doc["name"] != safe_name]
            project["documents"].append(
                {"id": document_id, "name": safe_name, "chunks": len(chunks)}
            )
            self._save_metadata()
            return {
                "project_id": project_id,
                "document": {"id": document_id, "name": safe_name, "chunks": len(chunks)},
            }

    def retrieve(self, project_id: str, query: str, limit: int = 5) -> list[dict[str, Any]]:
        with self._lock:
            project = self._get(project_id)
            collection = self._get_collection(project)
            total = collection.count()
            if not total:
                return []
            result = collection.query(
                query_texts=[query],
                n_results=min(max(1, limit), total),
                include=["documents", "metadatas", "distances"],
            )
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        return [
            {
                "content": text,
                "name": str(meta.get("source_name", "Project reference")),
                "score": max(0.0, 1.0 - float(distances[index])) if index < len(distances) else None,
            }
            for index, (text, meta) in enumerate(zip(documents, metadatas))
        ]

    def delete_project(self, project_id: str) -> None:
        with self._lock:
            project = self._get(project_id)
            collection = self._collections.get(project_id)
            if isinstance(collection, _SQLiteProjectCollection):
                collection.delete()
            else:
                try:
                    import chromadb

                    client = chromadb.PersistentClient(path=str(self.chroma_dir))
                    collection_names = {
                        getattr(item, "name", item) for item in client.list_collections()
                    }
                    if project["collection"] in collection_names:
                        client.delete_collection(project["collection"])
                except Exception as exc:
                    logger.warning(
                        "Could not delete ChromaDB collection for project %s: %s",
                        project_id,
                        exc,
                    )
                    _SQLiteProjectCollection(
                        self.project_dir / "project_vectors.sqlite3",
                        project["collection"],
                    ).delete()
            self._collections.pop(project_id, None)
            del self._projects[project_id]
            shutil.rmtree(self.project_dir / project_id, ignore_errors=False)
            self._save_metadata()

    def _get(self, project_id: str) -> dict[str, Any]:
        project = self._projects.get(project_id)
        if project is None:
            raise ValueError("Project was not found.")
        return project

    def _get_collection(self, project: dict[str, Any]) -> Any:
        project_id = project["id"]
        if project_id not in self._collections:
            try:
                self._collections[project_id] = _make_chroma_collection(
                    self.chroma_dir,
                    project["collection"],
                )
            except Exception as exc:
                logger.warning(
                    "ChromaDB unavailable for project %s; using SQLite vector index: %s",
                    project_id,
                    exc,
                )
                self._collections[project_id] = _SQLiteProjectCollection(
                    self.project_dir / "project_vectors.sqlite3",
                    project["collection"],
                )
        return self._collections[project_id]

    def _read_metadata(self) -> dict[str, dict[str, Any]]:
        if not self.metadata_path.exists():
            return {}
        payload = json.loads(self.metadata_path.read_text(encoding="utf-8"))
        projects = payload.get("projects", [])
        return {project["id"]: project for project in projects if isinstance(project, dict) and "id" in project}

    def _save_metadata(self) -> None:
        temporary = self.metadata_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({"projects": list(self._projects.values())}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(self.metadata_path)

    @staticmethod
    def _public_project(project: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": project["id"],
            "name": project["name"],
            "instructions": project["instructions"],
            "documents": list(project["documents"]),
            "created_at": project["created_at"],
            "collection": project["collection"],
        }


def _safe_filename(filename: str) -> str:
    name = PureWindowsPath(filename.replace("/", "\\")).name
    safe = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    if not safe or safe in {".", ".."} or safe.startswith(".env"):
        raise ValueError("Invalid or protected project filename.")
    return safe[:180]


class _SQLiteProjectCollection:
    """Project-scoped vector collection used when ChromaDB is unavailable."""

    def __init__(self, path: Path, collection: str) -> None:
        self.path = path
        self.collection = collection
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS project_vectors (
                    collection TEXT NOT NULL,
                    id TEXT NOT NULL,
                    document TEXT NOT NULL,
                    metadata TEXT NOT NULL,
                    embedding TEXT NOT NULL,
                    PRIMARY KEY (collection, id)
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path))
        conn.row_factory = sqlite3.Row
        return conn

    def get(self, where: dict[str, Any] | None = None) -> dict[str, list[str]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, metadata FROM project_vectors WHERE collection = ?",
                (self.collection,),
            ).fetchall()
        ids = [
            row["id"]
            for row in rows
            if not where
            or all(json.loads(row["metadata"]).get(key) == value for key, value in where.items())
        ]
        return {"ids": ids}

    def delete(
        self,
        ids: list[str] | None = None,
        where: dict[str, Any] | None = None,
    ) -> None:
        if ids:
            placeholders = ",".join("?" for _ in ids)
            with self._connect() as conn:
                conn.execute(
                    f"DELETE FROM project_vectors WHERE collection = ? AND id IN ({placeholders})",
                    [self.collection, *ids],
                )
            return
        if where:
            matching_ids = self.get(where=where)["ids"]
            if matching_ids:
                self.delete(ids=matching_ids)
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM project_vectors WHERE collection = ?", (self.collection,))

    def upsert(
        self,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None:
        rows = [
            (
                self.collection,
                document_id,
                document,
                json.dumps(metadata, ensure_ascii=False),
                json.dumps(embed_text_local(document)),
            )
            for document_id, document, metadata in zip(ids, documents, metadatas)
        ]
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO project_vectors (collection, id, document, metadata, embedding)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(collection, id) DO UPDATE SET
                    document = excluded.document,
                    metadata = excluded.metadata,
                    embedding = excluded.embedding
                """,
                rows,
            )

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM project_vectors WHERE collection = ?",
                (self.collection,),
            ).fetchone()
        return int(row[0])

    def query(
        self,
        query_texts: list[str],
        n_results: int,
        include: list[str] | None = None,
    ) -> dict[str, list[list[Any]]]:
        del include
        query_vector = embed_text_local(query_texts[0] if query_texts else "")
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, document, metadata, embedding
                FROM project_vectors WHERE collection = ?
                """,
                (self.collection,),
            ).fetchall()
        scored = []
        for row in rows:
            vector = json.loads(row["embedding"])
            similarity = sum(left * right for left, right in zip(query_vector, vector))
            scored.append((1.0 - similarity, row))
        scored.sort(key=lambda item: item[0])
        selected = scored[:max(0, n_results)]
        return {
            "ids": [[row["id"] for _, row in selected]],
            "documents": [[row["document"] for _, row in selected]],
            "metadatas": [[json.loads(row["metadata"]) for _, row in selected]],
            "distances": [[distance for distance, _ in selected]],
        }


def _extract_text(filename: str, content: bytes) -> str:
    suffix = Path(filename).suffix.casefold()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ValueError("PDF indexing requires the optional 'pypdf' package.") from exc

        return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(content)).pages)
    if suffix == ".docx":
        try:
            from docx import Document
        except ImportError as exc:
            raise ValueError("DOCX indexing requires the optional 'python-docx' package.") from exc

        document = Document(io.BytesIO(content))
        return "\n".join(paragraph.text for paragraph in document.paragraphs)
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Project reference file must contain UTF-8 text.") from exc


def _split_chunks(text: str) -> list[str]:
    normalized = text.replace("\x00", "").strip()
    chunks: list[str] = []
    start = 0
    while start < len(normalized):
        end = min(start + _CHUNK_CHARS, len(normalized))
        if end < len(normalized):
            boundary = normalized.rfind("\n", start + _CHUNK_CHARS // 2, end)
            if boundary > start:
                end = boundary
        chunks.append(normalized[start:end].strip())
        if end >= len(normalized):
            break
        start = max(start + 1, end - _CHUNK_OVERLAP)
    return [chunk for chunk in chunks if chunk]


def _utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
