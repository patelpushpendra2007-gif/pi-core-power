from __future__ import annotations

import os
import re
from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class Profile(BaseModel):
    label: str
    base_url: str
    model: str
    api_key_env: str | None = None
    context_tokens: int = Field(16384, ge=2048)
    max_output_tokens: int = Field(2048, ge=128)
    temperature: float = Field(0.2, ge=0, le=2)

    @property
    def api_key(self) -> str | None:
        return os.environ.get(self.api_key_env) if self.api_key_env else None

    @property
    def available(self) -> bool:
        return not self.api_key_env or bool(self.api_key)


class LLMConfig(BaseModel):
    default: str
    profiles: dict[str, Profile]

    def get(self, name: str | None) -> Profile:
        return self.profiles.get(name or "") or self.profiles[self.default]


def load(path: Path) -> LLMConfig:
    text = re.sub(r"\$\{(\w+)(?::-([^}]*))?\}", lambda m: os.environ.get(m[1]) or m[2] or "", path.read_text())
    config = LLMConfig.model_validate(yaml.safe_load(text))
    if config.default not in config.profiles:
        raise ValueError(f"{path}: default profile {config.default!r} is not defined")
    return config
