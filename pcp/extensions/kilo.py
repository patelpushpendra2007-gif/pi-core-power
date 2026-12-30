"""Connects a project to Kilo Code: copies the skills and registers PCP's MCP server."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

from pcp.skills.manager import LIBRARY_DIR


def setup_project(project: Path) -> list[str]:
    """Never overwrites a skill or a setting that is already there."""
    project = project.expanduser().resolve()
    if not project.is_dir():
        raise ValueError(f"{project} is not a folder.")

    target = project / ".kilo" / "skills"
    added = 0
    for source in sorted(LIBRARY_DIR.glob("*/SKILL.md")):
        destination = target / source.parent.name / "SKILL.md"
        if not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            added += 1
    lines = [f"Added {added} skills to {target}."]

    entry = {"type": "local", "command": [sys.executable, "-m", "pcp", "mcp", "--workspace", str(project)], "enabled": True}
    snippet = json.dumps({"mcp": {"pi-core-power": entry}}, indent=2)
    commented = next((p for p in (project / "kilo.jsonc", project / ".kilo" / "kilo.jsonc") if p.exists()), None)
    if commented is not None:
        # Rewriting this file would delete the person's comments.
        return [*lines, f"Add this to {commented} yourself:\n{snippet}"]

    path = next((p for p in (project / "kilo.json", project / ".kilo" / "kilo.json") if p.exists()), None)
    config: dict[str, Any] = {"$schema": "https://app.kilo.ai/config.json"}
    if path is not None:
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"{path} is not valid JSON ({exc}). Fix it and run this again.") from exc
        if not isinstance(config, dict) or not isinstance(config.get("mcp", {}), dict):
            raise ValueError(f"{path} does not look like a Kilo Code config.")
    path = path or project / "kilo.json"
    servers = config.setdefault("mcp", {})
    if "pi-core-power" in servers:
        return [*lines, f"{path} already has the pi-core-power server."]
    servers["pi-core-power"] = entry
    path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return [*lines, f"Added the pi-core-power MCP server to {path}. Restart Kilo Code to load it."]
