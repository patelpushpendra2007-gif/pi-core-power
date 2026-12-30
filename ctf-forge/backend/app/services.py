"""The long-lived objects, built once at startup, and database glue for them."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx
from sqlalchemy import select

from .config import Settings, get_settings
from .db import db
from .events import Hub
from .llm.client import LLM, OpenAICompatLLM
from .llm.config import LLMConfig
from .llm.config import load as load_llm
from .models import Command, File, Session, Target
from .rag.embed import make_embedder
from .rag.store import KnowledgeStore
from .sandbox.base import EgressTarget
from .sandbox.docker_driver import DockerDriver
from .sandbox.manager import AuditRecord, SandboxManager, SessionSpec
from .storage import Storage

log = logging.getLogger("forge")


class Services:
    settings: Settings
    hub: Hub
    storage: Storage
    sandboxes: SandboxManager
    llm_config: LLMConfig
    http: httpx.AsyncClient
    kb: KnowledgeStore | None = None
    _tasks: set[asyncio.Task[Any]]

    async def start(self) -> None:
        self.settings = get_settings()
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings.secret()  # create or validate now, not on the first login
        self.hub, self.storage, self._tasks = Hub(), Storage(self.settings.data_dir), set()
        self.llm_config, self.http = load_llm(self.settings.llm_config), httpx.AsyncClient()
        db.connect(self.settings.db_url)
        await db.migrate()
        self.sandboxes = SandboxManager(self.settings, DockerDriver(self.settings), self._spec, self._audit,
                                        self.hub.publish)
        self.spawn(self._load_knowledge())
        self.spawn(self._maintain())

    async def stop(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.sandboxes.shutdown()
        await self.http.aclose()
        await self.sandboxes.driver.close()
        await db.engine.dispose()

    def spawn(self, coro: Any) -> asyncio.Task[Any]:
        """Run in the background; keep a reference and log a crash."""
        task = asyncio.create_task(coro)
        self._tasks.add(task)

        def done(t: asyncio.Task[Any]) -> None:
            self._tasks.discard(t)
            if not t.cancelled() and t.exception():
                log.error("background task failed", exc_info=t.exception())

        task.add_done_callback(done)
        return task

    def llm(self, profile: str | None) -> LLM:
        return OpenAICompatLLM(self.llm_config.get(profile), self.http)

    async def _load_knowledge(self) -> None:
        s = self.settings
        embedder = await asyncio.to_thread(make_embedder, s.embedder, s.embedding_model)
        store = await asyncio.to_thread(KnowledgeStore, s.data_dir / "chroma", embedder)
        self.kb = store  # searchable while the first import still runs
        added = await store.ingest(s.knowledge_dir)
        log.info("knowledge base ready: %d chunks (%d new, %s)", store.count(), added, embedder.id)

    async def _maintain(self) -> None:
        async with db.session() as s:
            known = set((await s.scalars(select(Session.id))).all())
            # Runs do not survive a restart; make them resumable instead of stuck.
            for row in (await s.scalars(select(Session).where(Session.status == "running"))).all():
                row.status = "stopped"
            for file in (await s.scalars(select(File).where(File.status == "triaging"))).all():
                file.status = "failed"
            await s.commit()
        try:
            await self.sandboxes.reconcile(known)
        except Exception as exc:
            log.warning("sandboxes are not available: %s", exc)
        self.storage.purge_stale()
        await self.sandboxes.upkeep_forever()

    async def _spec(self, sid: str) -> SessionSpec | None:
        async with db.session() as s:
            session = await s.get(Session, sid)
            if session is None:
                return None
            files = (await s.scalars(select(File).where(File.session_id == sid))).all()
            return SessionSpec(session.user_id, [(self.storage.path(sid, f.id), f.name) for f in files],
                               await self.targets(sid))

    async def targets(self, sid: str) -> list[EgressTarget]:
        async with db.session() as s:
            rows = (await s.scalars(select(Target).where(Target.session_id == sid).order_by(Target.created_at))).all()
            return [EgressTarget(t.host, t.port, t.ip, t.alias) for t in rows]

    async def _audit(self, record: AuditRecord) -> None:
        r = record.result
        async with db.session() as s:
            s.add(Command(session_id=record.session_id, user_id=record.user_id, source=record.source,
                          command=record.command.replace("\0", "")[:20000], exit_code=r.exit_code,
                          duration_ms=r.duration_ms, timed_out=r.timed_out, truncated=r.truncated,
                          output_bytes=len(r.output)))
            await s.commit()


services = Services()
