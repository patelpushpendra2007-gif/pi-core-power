"""Example plugin: counts files and lines in the workspace."""

import asyncio
import os
from collections import Counter
from pathlib import Path

from pcp.config.loader import load_config
from pcp.tools.base import BaseTool, ToolResult

LANGUAGES = {
    ".py": "Python", ".js": "JavaScript", ".ts": "TypeScript", ".html": "HTML", ".css": "CSS",
    ".c": "C", ".cpp": "C++", ".java": "Java", ".go": "Go", ".rs": "Rust", ".md": "Markdown",
}
SKIP = {"node_modules", "__pycache__", "venv", "dist", "build"}


def count(root: Path) -> list[tuple[str, int, int]]:
    files: Counter[str] = Counter()
    lines: Counter[str] = Counter()
    for folder, names, filenames in os.walk(root):
        names[:] = [n for n in names if n not in SKIP and not n.startswith(".")]
        for filename in filenames:
            path = Path(folder) / filename
            language = LANGUAGES.get(path.suffix.lower())
            if language is None or path.is_symlink():
                continue
            files[language] += 1
            with path.open("rb") as handle:
                lines[language] += sum(1 for _ in handle)
    return [(language, files[language], total) for language, total in lines.most_common()]


class ProjectStatsTool(BaseTool):
    name = "project_stats"
    category = "workspace"
    description = "Count files and lines for each programming language in the workspace."
    parameters_schema = {"type": "object", "properties": {}}

    async def execute(self, **_) -> ToolResult:
        rows = await asyncio.to_thread(count, load_config().workspace_root)
        text = "\n".join(f"{name}: {files} files, {lines} lines" for name, files, lines in rows)
        return ToolResult(text=text or "No source files found.", data=rows)


def register_plugins(registry) -> None:
    registry.register(ProjectStatsTool())
