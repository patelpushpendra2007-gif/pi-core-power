"""Loads SKILL.md files (the open Agent Skills format) and picks the ones a request needs."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from pcp.config.loader import PCPConfig
from pcp.extensions.state import ExtensionState
from pcp.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

LIBRARY_DIR = Path(__file__).resolve().parent / "library"
_PROJECT_DIRS = (".agents/skills", ".kilo/skills", "skills")
_NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_MAX_SKILL_BYTES = 60_000


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    body: str
    source: str
    category: str = "general"
    keywords: tuple[str, ...] = field(default_factory=tuple)

    def summary(self, enabled: bool) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "source": self.source,
            "enabled": enabled,
        }


def parse_skill(path: Path, source: str) -> Skill:
    if path.stat().st_size > _MAX_SKILL_BYTES:
        raise ValueError("the file is larger than 60 KB")
    match = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", path.read_text(encoding="utf-8"), re.S)
    if not match:
        raise ValueError("YAML front matter is missing")
    meta = yaml.safe_load(match.group(1))
    if not isinstance(meta, dict):
        raise ValueError("front matter must be a mapping")
    name, description = meta.get("name"), meta.get("description")
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name) or len(name) > 64:
        raise ValueError("name must be lowercase words joined by hyphens")
    if not isinstance(description, str) or not description.strip():
        raise ValueError("description is missing")
    extra = meta.get("metadata") if isinstance(meta.get("metadata"), dict) else {}
    keywords = tuple(k.strip().lower() for k in str(extra.get("keywords", "")).split(",") if k.strip())
    return Skill(
        name=name,
        description=description.strip()[:1024],
        body=match.group(2).strip(),
        source=source,
        category=str(extra.get("category", "general")),
        keywords=keywords,
    )


class SkillManager:
    def __init__(self, config: PCPConfig, state: ExtensionState) -> None:
        self.config = config
        self.state = state
        self.errors: list[str] = []
        self._extra_dirs: dict[str, Path] = {}
        self._skills: dict[str, Skill] = {}
        self.reload()

    def reload(self) -> None:
        """Scan again. A project's own skill replaces a built-in one with the same name."""
        self.errors = []
        self._skills = {}
        self._scan(LIBRARY_DIR, "built-in")
        for label, directory in self._extra_dirs.items():
            self._scan(directory, f"plugin:{label}")
        for relative in _PROJECT_DIRS:
            self._scan(self.config.workspace_root / relative, "project")

    def add_plugin_dir(self, plugin: str, directory: Path) -> None:
        self._extra_dirs[plugin] = directory
        self.reload()

    def remove_plugin_dir(self, plugin: str) -> None:
        if self._extra_dirs.pop(plugin, None) is not None:
            self.reload()

    def _scan(self, directory: Path, source: str) -> None:
        if not directory.is_dir():
            return
        for path in sorted(directory.glob("*/SKILL.md")):
            try:
                skill = parse_skill(path, source)
            except (OSError, UnicodeError, ValueError, yaml.YAMLError) as exc:
                self.errors.append(f"{path.parent.name}: {exc}")
                logger.warning("Skipped skill %s: %s", path, exc)
                continue
            self._skills[skill.name] = skill

    def is_enabled(self, name: str) -> bool:
        return name in self._skills and self.state.get("skills", name, default=True)

    def set_enabled(self, name: str, enabled: bool) -> dict[str, Any]:
        if name not in self._skills:
            raise ValueError(f"Skill '{name}' was not found.")
        self.state.set("skills", name, enabled)
        return self._skills[name].summary(enabled)

    def list(self) -> list[dict[str, Any]]:
        rows = [skill.summary(self.is_enabled(skill.name)) for skill in self._skills.values()]
        return sorted(rows, key=lambda row: (row["category"], row["name"]))

    def get(self, name: str) -> Skill | None:
        return self._skills.get(name) if self.is_enabled(name) else None

    def catalog(self) -> str:
        return "\n".join(f"- {r['name']}: {r['description']}" for r in self.list() if r["enabled"])

    def split_command(self, text: str) -> tuple[Skill | None, str]:
        """Turn '/skill-name do this' into the skill and 'do this'."""
        match = re.match(r"\s*/([a-z0-9-]+)(?:\s+(.*))?\Z", text, re.S)
        skill = self.get(match.group(1)) if match else None
        if skill is None or match is None:
            return None, text
        return skill, (match.group(2) or "").strip() or f"Start the {skill.name} workflow and ask for what you need."

    def select(self, text: str, limit: int = 2) -> list[Skill]:
        """Pick skills by the keywords they declare. Longer phrases count for more."""
        lowered = text.lower()
        scored: list[tuple[int, str, Skill]] = []
        for skill in self._skills.values():
            if not skill.keywords or not self.is_enabled(skill.name):
                continue
            score = sum(
                1 + keyword.count(" ") + keyword.count("-")
                for keyword in skill.keywords
                if re.search(rf"(?<![\w-]){re.escape(keyword)}(?![\w-])", lowered)
            )
            if score:
                scored.append((-score, skill.name, skill))
        return [skill for _, _, skill in sorted(scored, key=lambda row: row[:2])[:limit]]


def render_skills(skills: list[Skill]) -> str:
    if not skills:
        return ""
    return "\n\n".join(f"## Active skill: {skill.name}\n{skill.body}" for skill in skills)


class LoadSkillTool(BaseTool):
    name = "load_skill"
    category = "skills"
    description = "Read the full instructions of one skill by name."
    parameters_schema = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}

    def __init__(self, skills: SkillManager) -> None:
        self.skills = skills

    async def execute(self, name: str = "", **_: Any) -> ToolResult:
        skill = self.skills.get(name.strip())
        if skill is None:
            return ToolResult(success=False, error=f"Skill '{name}' is missing or turned off.")
        return ToolResult(text=skill.body, data={"name": skill.name})
