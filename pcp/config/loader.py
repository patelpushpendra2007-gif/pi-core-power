"""Typed YAML + environment configuration loader for Pi Core Power 6.1."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import AliasChoices, BaseModel, Field


class ActiveModelConfig(BaseModel):
    """Active primary LLM provider and model."""

    provider: str = "gemini"
    model: str = "gemini-3.5-flash-lite"


class ProviderConfig(BaseModel):
    """Configuration for an individual LLM provider."""

    enabled: bool = True
    api_key_env: str = ""
    base_url_env: str | None = None
    default_base_url: str | None = None
    default_model: str = ""
    vision_model: str | None = None
    image_gen_model: str | None = None
    stt_model: str | None = None
    tts_model: str | None = None
    available_models: list[str] = Field(default_factory=list)
    tiers: dict[str, str] = Field(default_factory=dict)
    temperature: float = 0.3
    max_output_tokens: int = Field(
        default=8192,
        validation_alias=AliasChoices("max_output_tokens", "max_tokens"),
    )
    timeout_seconds: int = 60
    fallback_after_seconds: int = 40

    @property
    def max_tokens(self) -> int:
        """Backward-compatible name used by provider SDKs."""
        return self.max_output_tokens

    def resolve_api_key(self) -> str | None:
        """Read API key from environment without mutating config files."""
        if not self.api_key_env:
            return None
        val = os.getenv(self.api_key_env, "").strip()
        return val or None

    def resolve_base_url(self) -> str | None:
        """Read custom base URL from environment or fallback default."""
        if self.base_url_env:
            val = os.getenv(self.base_url_env, "").strip()
            if val:
                return val
        return self.default_base_url


class ModelsConfig(BaseModel):
    """Root model switching configuration loaded from config/models.yaml."""

    active: ActiveModelConfig = Field(default_factory=ActiveModelConfig)
    fallback_order: list[str] = Field(default_factory=lambda: ["gemini", "openai", "claude", "local"])
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)
    role_overrides: dict[str, str | None] = Field(default_factory=dict)


class SystemSettings(BaseModel):
    name: str = "Pi Core Power 6.1"
    short_name: str = "PCP 6.1"
    version: str = "6.1.0"
    default_language: str = "en"
    data_dir: str = "data"
    outputs_dir: str = "outputs"
    uploads_dir: str = "uploads"
    plugins_dir: str = "plugins"


class MemorySettings(BaseModel):
    sqlite_path: str = "data/pcp_state.db"
    chroma_dir: str = "data/chroma_db"
    chroma_collection: str = "pcp_long_term_memory"
    short_term_max_turns: int = 20
    short_term_token_budget: int = 16000
    long_term_top_k: int = 5
    require_permission_for_long_term: bool = True


class VerificationSettings(BaseModel):
    enabled: bool = True
    auto_web_crosscheck_for_research: bool = True
    max_search_queries_per_check: int = 3
    max_sources_to_read: int = 3
    high_confidence_threshold: float = 0.80
    medium_confidence_threshold: float = 0.50
    enable_self_critique: bool = True
    max_critique_revisions: int = 1


class MultiAgentSettings(BaseModel):
    enabled: bool = True
    max_revisions: int = 2
    max_steps: int = 6


class SandboxSettings(BaseModel):
    timeout_seconds: int = 15
    max_output_chars: int = 12000
    allow_network: bool = False


class WebSettings(BaseModel):
    search_max_results: int = 5
    page_read_timeout_seconds: int = 12
    page_read_max_chars: int = 10000


class BrowserSettings(BaseModel):
    enabled: bool = True
    headless: bool = True
    action_timeout_seconds: int = 25
    max_text_chars: int = 12000
    max_elements: int = 60
    allow_local_dev: bool = False


class VoiceSettings(BaseModel):
    default_tts_backend: str = "edge"
    default_stt_backend: str = "auto"
    default_voices: dict[str, str] = Field(default_factory=dict)


class SafetySettings(BaseModel):
    enabled: bool = True
    strict_sandbox_ast: bool = True


class AppSettings(BaseModel):
    """Complete system settings loaded from config/settings.yaml."""

    system: SystemSettings = Field(default_factory=SystemSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    verification: VerificationSettings = Field(default_factory=VerificationSettings)
    multi_agent: MultiAgentSettings = Field(default_factory=MultiAgentSettings)
    sandbox: SandboxSettings = Field(default_factory=SandboxSettings)
    web: WebSettings = Field(default_factory=WebSettings)
    browser: BrowserSettings = Field(default_factory=BrowserSettings)
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    safety: SafetySettings = Field(default_factory=SafetySettings)


class ConnectorsConfig(BaseModel):
    """External API connector config loaded from config/connectors.yaml."""

    builtin: dict[str, Any] = Field(default_factory=dict)
    custom_connectors: dict[str, Any] = Field(default_factory=dict)


class PCPConfig(BaseModel):
    """Aggregated runtime configuration with workspace path resolution."""

    root_dir: Path
    models: ModelsConfig
    settings: AppSettings
    connectors: ConnectorsConfig

    model_config = {"arbitrary_types_allowed": True}

    @property
    def workspace_root(self) -> Path:
        """Return the configured workspace root, defaulting to this project."""
        configured_root = os.getenv("PCP_WORKSPACE_ROOT", "").strip()
        return Path(configured_root).expanduser().resolve() if configured_root else self.root_dir.resolve()

    def resolve_path(self, relative_or_abs: str | Path) -> Path:
        """Resolve a path relative to project root_dir and ensure parent exists if needed."""
        p = Path(relative_or_abs)
        if os.environ.get("VERCEL"):
            serverless_path = self._resolve_serverless_storage_path(p)
            if serverless_path is not None:
                return serverless_path
        if p.is_absolute():
            return p
        return (self.root_dir / p).resolve()

    def _resolve_serverless_storage_path(self, requested: Path) -> Path | None:
        storage_root = Path(os.environ.get("TMPDIR", "/tmp")) / "pi-core-power"
        configured_roots = (
            ("data", self.settings.system.data_dir),
            ("outputs", self.settings.system.outputs_dir),
            ("uploads", self.settings.system.uploads_dir),
            ("plugins", self.settings.system.plugins_dir),
            ("data", self.settings.memory.chroma_dir),
            ("data", self.settings.memory.sqlite_path),
        )
        for bucket, configured in configured_roots:
            configured_path = Path(configured).expanduser()
            if configured_path.is_absolute():
                configured_absolute = configured_path.resolve()
                requested_absolute = (
                    requested.resolve()
                    if requested.is_absolute()
                    else (self.root_dir / requested).resolve()
                )
            else:
                configured_absolute = (self.root_dir / configured_path).resolve()
                requested_absolute = (
                    requested.resolve()
                    if requested.is_absolute()
                    else (self.root_dir / requested).resolve()
                )
            try:
                remainder = requested_absolute.relative_to(configured_absolute)
            except ValueError:
                continue
            return (storage_root / bucket / remainder).resolve()
        return None

    def ensure_runtime_dirs(self) -> None:
        """Create required data, outputs, uploads, and plugins directories."""
        for rel in (
            self.settings.system.data_dir,
            self.settings.system.outputs_dir,
            self.settings.system.uploads_dir,
            self.settings.system.plugins_dir,
            Path(self.settings.system.outputs_dir) / "images",
            Path(self.settings.system.outputs_dir) / "audio",
            Path(self.settings.system.outputs_dir) / "files",
            Path(self.settings.system.outputs_dir) / "sandbox",
        ):
            self.resolve_path(rel).mkdir(parents=True, exist_ok=True)

    def save_models_config(self) -> None:
        """Persist updated active model selection back to config/models.yaml."""
        models_path = self.root_dir / "config" / "models.yaml"
        models_path.parent.mkdir(parents=True, exist_ok=True)
        active = {"active": {"provider": self.models.active.provider, "model": self.models.active.model}}
        block = yaml.safe_dump(active, sort_keys=False, allow_unicode=True)
        text = models_path.read_text(encoding="utf-8") if models_path.exists() else ""
        # Replace only this block, so the comments in the file survive.
        updated, found = re.subn(r"(?m)^active:[^\n]*\n(?:[ \t]+[^\n]*(?:\n|\Z))*", lambda _: block, text, count=1)
        models_path.write_text(updated if found else block + text, encoding="utf-8")


def find_project_root(start_dir: Path | None = None) -> Path:
    """Locate project root containing config/models.yaml or pyproject.toml."""
    candidates = [start_dir] if start_dir else []
    candidates.extend([Path.cwd(), Path(__file__).resolve().parents[2]])
    for base in candidates:
        if not base:
            continue
        cur = base.resolve()
        for parent in [cur, *cur.parents]:
            if (parent / "config" / "models.yaml").exists():
                return parent
    return Path(__file__).resolve().parents[2]


def load_config(root_dir: Path | str | None = None) -> PCPConfig:
    """Load .env and all YAML config files into a validated PCPConfig object."""
    root = Path(root_dir).resolve() if root_dir else find_project_root()
    env_file = root / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=True)

    models_data = _read_yaml(root / "config" / "models.yaml")
    settings_data = _read_yaml(root / "config" / "settings.yaml")
    connectors_data = _read_yaml(root / "config" / "connectors.yaml")

    cfg = PCPConfig(
        root_dir=root,
        models=ModelsConfig.model_validate(models_data),
        settings=AppSettings.model_validate(settings_data),
        connectors=ConnectorsConfig.model_validate(connectors_data),
    )
    # A hosted copy cannot write its config file, so environment variables can choose the model.
    provider = os.getenv("PCP_PROVIDER", "").strip().lower()
    if provider in cfg.models.providers:
        cfg.models.active.provider = provider
        cfg.models.active.model = cfg.models.providers[provider].default_model
    cfg.models.active.model = os.getenv("PCP_MODEL", "").strip() or cfg.models.active.model
    cfg.ensure_runtime_dirs()
    return cfg


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data if isinstance(data, dict) else {}
