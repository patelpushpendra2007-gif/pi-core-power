"""Uploaded files on the backend's disk, and resumable chunked uploads."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .models import new_id

RESERVED = {"work", "extracted"}


def safe_filename(name: str) -> str:
    """One plain path component that no tool can mistake for an option or a hidden file."""
    base = re.split(r"[/\\]", name)[-1]
    base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip().lstrip(".-") or "file"
    stem, dot, ext = base.rpartition(".")
    while len(base.encode()) > 180:
        stem = stem[:-1] if dot else base[:-1]
        base = f"{stem}{dot}{ext}" if dot and len(ext) < 20 else base[:-1]
    return f"{base}_" if base in RESERVED else base


@dataclass
class Upload:
    id: str
    session_id: str
    name: str
    size: int
    chunk_bytes: int

    @property
    def chunks(self) -> int:
        return max(1, -(-self.size // self.chunk_bytes))

    def expected(self, index: int) -> int:
        return self.chunk_bytes if index < self.chunks - 1 else self.size - self.chunk_bytes * (self.chunks - 1)


class Storage:
    def __init__(self, root: Path) -> None:
        self.files, self.uploads = root / "files", root / "uploads"
        for path in (self.files, self.uploads):
            path.mkdir(parents=True, exist_ok=True)

    def path(self, session_id: str, file_id: str) -> Path:
        return self.files / session_id / file_id

    def begin(self, session_id: str, name: str, size: int, chunk_bytes: int) -> Upload:
        upload = Upload(new_id(), session_id, name, size, chunk_bytes)
        folder = self.uploads / upload.id
        folder.mkdir()
        (folder / "meta.json").write_text(json.dumps(asdict(upload)))
        return upload

    def get(self, upload_id: str) -> Upload | None:
        if not re.fullmatch(r"[0-9a-f]{32}", upload_id):
            return None
        try:
            return Upload(**json.loads((self.uploads / upload_id / "meta.json").read_text()))
        except (OSError, ValueError):
            return None

    def part(self, upload: Upload, index: int) -> Path:
        return self.uploads / upload.id / f"{index}.part"

    def received(self, upload: Upload) -> list[int]:
        return sorted(int(p.stem) for p in (self.uploads / upload.id).glob("*.part"))

    def finish(self, upload: Upload, file_id: str) -> str:
        """Join the chunks into the store and return the SHA-256."""
        target = self.path(upload.session_id, file_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        with target.open("wb") as out:
            for index in range(upload.chunks):
                with self.part(upload, index).open("rb") as part:
                    while block := part.read(1 << 20):
                        digest.update(block)
                        out.write(block)
        self.abort(upload)
        return digest.hexdigest()

    def abort(self, upload: Upload) -> None:
        shutil.rmtree(self.uploads / upload.id, ignore_errors=True)

    def delete_session(self, session_id: str) -> None:
        shutil.rmtree(self.files / session_id, ignore_errors=True)

    def purge_stale(self, hours: int = 24) -> None:
        for folder in self.uploads.iterdir():
            if folder.stat().st_mtime < time.time() - hours * 3600:
                shutil.rmtree(folder, ignore_errors=True)
