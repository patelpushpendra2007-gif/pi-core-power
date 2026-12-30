"""Folder plugins: a manifest plus optional Python tools and skills.

A plugin's Python code runs with the same rights as the app. New plugins therefore
stay off until the owner turns them on, and nothing is downloaded by the app.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from pcp.config.loader import PCPConfig
from pcp.extensions.state import ExtensionState
from pcp.skills.manager import SkillManager
from pcp.tools.base import BaseTool
from pcp.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)
MANIFEST = "plugin.json"
_NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class PluginManifest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(max_length=64)
    version: str = Field(default="0.1.0", max_length=32)
    description: str = Field(default="", max_length=500)
    author: str = Field(default="", max_length=120)
    entry: str = ""
    skills: str = ""
    permissions: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not _NAME_RE.fullmatch(value):
            raise ValueError("must be lowercase words joined by hyphens")
        return value


class PluginRegistrar:
    """The part of the tool registry a plugin may use: adding its own tools."""

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry
        self.names: list[str] = []

    def register(self, tool: BaseTool) -> None:
        if not isinstance(tool, BaseTool):
            raise TypeError("a plugin may only register BaseTool instances")
        if self._registry.get(tool.name) is not None:
            raise ValueError(f"tool name '{tool.name}' is already taken")
        self._registry.register(tool)
        self.names.append(tool.name)


class PluginManager:
    def __init__(
        self, config: PCPConfig, registry: ToolRegistry, skills: SkillManager, state: ExtensionState
    ) -> None:
        self.registry = registry
        self.skills = skills
        self.state = state
        folder = config.settings.system.plugins_dir
        self.dirs = list(dict.fromkeys([(config.root_dir / folder).resolve(), config.resolve_path(folder)]))
        self._found: dict[str, tuple[PluginManifest, Path]] = {}
        self._loaded: dict[str, list[str]] = {}
        self.errors: dict[str, str] = {}
        self.discover()
        for name in list(self._found):
            if self.state.get("plugins", name, default=False):
                try:
                    self._load(name)
                except RuntimeError as exc:
                    logger.warning("%s", exc)

    def discover(self) -> None:
        self._found = {}
        for base in self.dirs:
            for manifest_path in sorted(base.glob(f"*/{MANIFEST}")) if base.is_dir() else []:
                try:
                    manifest = read_manifest(manifest_path.parent)
                except ValueError as exc:
                    self.errors[manifest_path.parent.name] = str(exc)
                    continue
                self._found[manifest.name] = (manifest, manifest_path.parent)

    def list(self) -> list[dict[str, Any]]:
        rows = [
            {
                **manifest.model_dump(exclude={"entry", "skills"}),
                "enabled": name in self._loaded,
                "tools": self._loaded.get(name, []),
                "runs_code": bool(manifest.entry),
                "error": self.errors.get(name, ""),
            }
            for name, (manifest, _) in sorted(self._found.items())
        ]
        rows += [
            {"name": name, "enabled": False, "tools": [], "runs_code": False, "error": error, "description": "",
             "version": "", "author": "", "permissions": []}
            for name, error in sorted(self.errors.items())
            if name not in self._found
        ]
        return rows

    def set_enabled(self, name: str, enabled: bool) -> dict[str, Any]:
        if name not in self._found:
            raise ValueError(f"Plugin '{name}' was not found.")
        if enabled:
            self._load(name)
        else:
            self._unload(name)
        self.state.set("plugins", name, enabled)
        return next(row for row in self.list() if row["name"] == name)

    def _load(self, name: str) -> None:
        if name in self._loaded:
            return
        manifest, folder = self._found[name]
        registrar = PluginRegistrar(self.registry)
        module_name = f"pcp_plugin_{name.replace('-', '_')}"
        try:
            if manifest.entry:
                spec = importlib.util.spec_from_file_location(module_name, _inside(folder, manifest.entry))
                if spec is None or spec.loader is None:
                    raise ValueError("the entry file cannot be loaded")
                module = importlib.util.module_from_spec(spec)
                sys.modules[module_name] = module
                spec.loader.exec_module(module)
                module.register_plugins(registrar)
            if manifest.skills:
                self.skills.add_plugin_dir(name, _inside(folder, manifest.skills))
        except Exception as exc:
            for tool_name in registrar.names:
                self.registry.unregister(tool_name)
            sys.modules.pop(module_name, None)
            self.errors[name] = f"{type(exc).__name__}: {exc}"
            raise RuntimeError(f"Plugin '{name}' failed to load: {exc}") from exc
        self.errors.pop(name, None)
        self._loaded[name] = registrar.names

    def _unload(self, name: str) -> None:
        for tool_name in self._loaded.pop(name, []):
            self.registry.unregister(tool_name)
        sys.modules.pop(f"pcp_plugin_{name.replace('-', '_')}", None)
        self.skills.remove_plugin_dir(name)


def read_manifest(folder: Path) -> PluginManifest:
    try:
        return PluginManifest.model_validate(json.loads((folder / MANIFEST).read_text(encoding="utf-8")))
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ValueError(f"{MANIFEST}: {'.'.join(map(str, first['loc']))} {first['msg']}") from exc
    except (OSError, ValueError) as exc:
        raise ValueError(f"{MANIFEST} cannot be read: {exc}") from exc


def install_plugin(source: Path, plugins_dir: Path) -> PluginManifest:
    """Copy a plugin folder that is already on this computer. It stays off until enabled."""
    manifest = read_manifest(source)
    target = plugins_dir / manifest.name
    if target.exists():
        raise ValueError(f"Plugin '{manifest.name}' is already installed at {target}.")
    if any(path.is_symlink() for path in source.rglob("*")):
        raise ValueError("Plugins may not contain symbolic links.")
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(".git", "__pycache__", ".env*"))
    return manifest


def create_plugin(name: str, plugins_dir: Path) -> Path:
    """Write a small working plugin to start from."""
    if not _NAME_RE.fullmatch(name):
        raise ValueError("Plugin names use lowercase words joined by hyphens.")
    folder = plugins_dir / name
    if folder.exists():
        raise ValueError(f"{folder} already exists.")
    tool, cls = name.replace("-", "_"), "".join(part.title() for part in name.split("-"))
    (folder / "skills" / f"{name}-guide").mkdir(parents=True)
    manifest = {
        "name": name, "version": "0.1.0", "description": "Describe what this plugin adds.",
        "entry": "plugin.py", "skills": "skills", "permissions": [],
    }
    (folder / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (folder / "plugin.py").write_text(
        f'''from pcp.tools.base import BaseTool, ToolResult


class {cls}Tool(BaseTool):
    name = "{tool}"
    category = "plugin"
    description = "Say what this tool does and when to use it."
    parameters_schema = {{"type": "object", "properties": {{"text": {{"type": "string"}}}}}}

    async def execute(self, text: str = "", **_) -> ToolResult:
        return ToolResult(text=text.upper())


def register_plugins(registry) -> None:
    registry.register({cls}Tool())
''',
        encoding="utf-8",
    )
    (folder / "skills" / f"{name}-guide" / "SKILL.md").write_text(
        f"---\nname: {name}-guide\ndescription: Explains when and how to use the {name} plugin.\n---\n\n"
        f"Call the `{tool}` tool when the user asks for it.\n",
        encoding="utf-8",
    )
    return folder


def _inside(folder: Path, relative: str) -> Path:
    target = (folder / relative).resolve()
    if not target.is_relative_to(folder.resolve()) or not target.exists():
        raise ValueError(f"'{relative}' is missing or outside the plugin folder")
    return target
