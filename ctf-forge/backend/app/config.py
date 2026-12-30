"""Settings from the environment. Every variable is prefixed FORGE_ (see .env.example)."""
from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MB = 1024 * 1024
ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FORGE_", env_file=".env", extra="ignore")

    data_dir: Path = ROOT / "data"
    database_url: str = ""  # empty = SQLite in data_dir
    llm_config: Path = Path(__file__).resolve().parents[1] / "config" / "llm.yaml"
    knowledge_dir: Path = ROOT / "knowledge_base"

    # auth
    jwt_secret: str = ""  # empty = generated once and kept in data_dir
    jwt_hours: int = 24 * 7
    cookie_secure: bool = False  # set true behind HTTPS
    allow_registration: bool = True
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8080,http://127.0.0.1:8080"

    # uploads
    max_upload_bytes: int = 500 * MB
    chunk_bytes: int = 8 * MB
    max_extract_mb: int = 1024

    # sandbox
    sandbox_image: str = "ctf-forge/sandbox:latest"
    egress_image: str = "ctf-forge/egress:latest"
    sandbox_runtime: str = ""  # e.g. "runsc" for gVisor
    sandbox_cpus: float = 2.0
    sandbox_memory_mb: int = 4096
    sandbox_pids: int = 512
    sandbox_disk_mb: int = 4096  # /challenge quota
    sandbox_tmp_mb: int = 1024
    sandbox_idle_minutes: int = 30
    max_sandboxes: int = 10
    max_targets: int = 5
    allow_docker_targets: bool = False  # let a target be another container / the host bridge

    # commands
    command_timeout: int = 60
    max_command_timeout: int = 600
    output_cap_bytes: int = 1 * MB

    # rag
    embedder: str = "auto"  # auto | sentence-transformers | hashing
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    reaper_seconds: int = Field(default=30, ge=5)

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite+aiosqlite:///{self.data_dir / 'forge.db'}"

    @property
    def origins(self) -> set[str]:
        return {o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()}

    def secret(self) -> str:
        """The JWT signing key; generated on first start when none is configured."""
        if self.jwt_secret:
            if len(self.jwt_secret) < 32:
                raise ValueError("FORGE_JWT_SECRET must be at least 32 characters")
            return self.jwt_secret
        path = self.data_dir / "jwt.secret"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch(mode=0o600)
            path.write_text(secrets.token_urlsafe(48))
        return path.read_text().strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()
