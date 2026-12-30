from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from .config import get_settings


class Database:
    engine: AsyncEngine
    session: async_sessionmaker[AsyncSession]

    def connect(self, url: str) -> None:
        self.engine = create_async_engine(url, pool_pre_ping=True)
        self.session = async_sessionmaker(self.engine, expire_on_commit=False)
        if url.startswith("sqlite"):
            @event.listens_for(self.engine.sync_engine, "connect")
            def _pragmas(connection: Any, _record: Any) -> None:
                cursor = connection.cursor()
                for pragma in ("foreign_keys=ON", "journal_mode=WAL", "busy_timeout=10000"):
                    cursor.execute(f"PRAGMA {pragma}")
                cursor.close()

    async def migrate(self) -> None:
        """Bring the schema up to date (same as `alembic upgrade head`)."""
        import asyncio
        from pathlib import Path

        from alembic import command
        from alembic.config import Config

        cfg = Config()
        cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
        cfg.set_main_option("sqlalchemy.url", get_settings().db_url.replace("%", "%%"))
        await asyncio.to_thread(command.upgrade, cfg, "head")


db = Database()


async def get_db() -> AsyncIterator[AsyncSession]:
    async with db.session() as session:
        yield session
