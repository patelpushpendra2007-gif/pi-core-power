"""Versioned snapshots for paired Web Tutor devices. No chat history is stored."""

from __future__ import annotations

import asyncio
import gzip
import json
import sqlite3
from contextlib import closing
from pathlib import Path


def encode(snapshot):
    raw = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    return gzip.compress(raw, compresslevel=3, mtime=0)


def decode(body):
    # Existing pairings use plain JSON arrays. Keep the revision path stable.
    return json.loads(gzip.decompress(body) if body.startswith(b"\x1f\x8b") else body)


class Collision(Exception):
    """Another device published this revision first."""


class LocalStore:
    def __init__(self, path: Path):
        self.path = path

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("CREATE TABLE IF NOT EXISTS tutors (id TEXT PRIMARY KEY, rev INTEGER, body BLOB)")
        return db

    async def read(self, profile):
        def load():
            with closing(self._connect()) as db:
                row = db.execute("SELECT rev,body FROM tutors WHERE id=?", (profile,)).fetchone()
                return (row[0], decode(row[1])) if row else (0, [])
        return await asyncio.to_thread(load)

    async def write(self, profile, revision, body):
        def save():
            with closing(self._connect()) as db, db:
                if revision:
                    changed = db.execute("UPDATE tutors SET rev=rev+1,body=? WHERE id=? AND rev=?",
                                         (body, profile, revision))
                else:
                    changed = db.execute("INSERT OR IGNORE INTO tutors VALUES (?,1,?)", (profile, body))
                if changed.rowcount != 1:
                    raise Collision
        await asyncio.to_thread(save)


class PrivateBlobStore:
    """Publish immutable revision paths. Concurrent writers cannot overwrite each other."""

    @staticmethod
    def prefix(profile):
        return f"web-tutor/v2/{profile}/"

    async def read(self, profile):
        from vercel import blob

        for _ in range(3):
            versions = [int(file.pathname.rsplit("/", 1)[-1][:-5])
                        async for file in blob.query_blobs(prefix=self.prefix(profile))
                        if file.pathname.endswith(".json")]
            if not versions:
                return 0, []
            latest = max(versions)
            try:
                result = await blob.get_blob(f"{self.prefix(profile)}{latest}.json", access="private")
                return latest, await asyncio.to_thread(decode, result.body)
            except blob.BlobNotFoundError:
                # A writer may have replaced the listed snapshot between list and get.
                continue
        raise Collision

    async def write(self, profile, revision, body):
        from vercel import blob

        prefix = self.prefix(profile)
        try:
            await blob.put_blob(f"{prefix}{revision+1}.json", body, access="private",
                                add_random_suffix=False, allow_overwrite=False, content_type="application/gzip")
        except blob.BlobError:
            # The SDK can report a duplicate path as a generic BlobError.
            if any([True async for obj in blob.query_blobs(prefix=prefix)
                    if obj.pathname == f"{prefix}{revision+1}.json"]):
                raise Collision from None
            raise
        if revision:
            try:
                await blob.delete_blob(f"{prefix}{revision}.json")
            except blob.BlobError:
                # The current snapshot has already been committed.
                pass
