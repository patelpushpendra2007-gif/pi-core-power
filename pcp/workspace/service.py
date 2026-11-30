"""Root-confined text file access for the workspace editor and agent tools."""

from __future__ import annotations

import difflib
import os
from pathlib import Path
from typing import Any

from pcp.config.loader import PCPConfig

_PROTECTED_NAME_PREFIXES = (".env",)
_SKIP_DIRECTORY_NAMES = {".git", ".venv", "__pycache__", "node_modules", "data", "outputs", "uploads"}
_MAX_TEXT_BYTES = 1_000_000
_MAX_SEARCH_FILES = 5000


class WorkspaceService:
    """Workspace file operations that reject traversal, symlink escapes, and secrets."""

    def __init__(self, config: PCPConfig) -> None:
        self.root = config.workspace_root.resolve()

    def resolve(self, requested_path: str | Path = ".") -> Path:
        raw = Path(requested_path or ".").expanduser()
        candidate = raw if raw.is_absolute() else self.root / raw
        resolved = candidate.resolve()
        try:
            relative = resolved.relative_to(self.root)
        except ValueError as exc:
            raise ValueError("Access outside the configured workspace is denied.") from exc
        if any(self._is_protected_name(part) for part in relative.parts):
            raise ValueError("Environment files are protected from workspace access.")
        return resolved

    def list_files(self, path: str = ".", limit: int = 500) -> list[dict[str, Any]]:
        directory = self.resolve(path)
        if not directory.is_dir():
            raise ValueError("The requested workspace path is not a directory.")
        entries: list[dict[str, Any]] = []
        for child in sorted(directory.iterdir(), key=lambda item: (not item.is_dir(), item.name.casefold())):
            if self._is_protected_name(child.name):
                continue
            try:
                safe_child = self.resolve(child)
            except ValueError:
                continue
            entries.append(
                {
                    "name": child.name,
                    "path": safe_child.relative_to(self.root).as_posix(),
                    "is_dir": child.is_dir(),
                }
            )
            if len(entries) >= max(1, min(limit, 1000)):
                break
        return entries

    def read_file(self, path: str, max_chars: int = 200_000) -> dict[str, Any]:
        target = self.resolve(path)
        if not target.is_file():
            raise ValueError("The requested workspace file does not exist.")
        if target.stat().st_size > _MAX_TEXT_BYTES:
            raise ValueError("Workspace text files are limited to 1 MB.")
        content = target.read_text(encoding="utf-8")
        limit = max(1, min(max_chars, _MAX_TEXT_BYTES))
        return {
            "path": target.relative_to(self.root).as_posix(),
            "content": content[:limit],
            "truncated": len(content) > limit,
        }

    def search_code(self, query: str, path: str = ".", limit: int = 100) -> list[dict[str, Any]]:
        if not query:
            raise ValueError("Search query cannot be empty.")
        search_root = self.resolve(path)
        if not search_root.is_dir():
            raise ValueError("The search path is not a directory.")
        matches: list[dict[str, Any]] = []
        visited_files = 0
        for current, dirs, filenames in os.walk(search_root, followlinks=False):
            dirs[:] = [
                name
                for name in dirs
                if name.casefold() not in _SKIP_DIRECTORY_NAMES and not self._is_protected_name(name)
            ]
            for filename in filenames:
                if self._is_protected_name(filename):
                    continue
                candidate = Path(current) / filename
                try:
                    safe_candidate = self.resolve(candidate)
                    if safe_candidate.stat().st_size > _MAX_TEXT_BYTES:
                        continue
                    content = safe_candidate.read_text(encoding="utf-8")
                except (OSError, UnicodeError, ValueError):
                    continue
                visited_files += 1
                if query.casefold() in content.casefold():
                    for line_number, line in enumerate(content.splitlines(), start=1):
                        if query.casefold() in line.casefold():
                            matches.append(
                                {
                                    "path": safe_candidate.relative_to(self.root).as_posix(),
                                    "line": line_number,
                                    "text": line[:500],
                                }
                            )
                            if len(matches) >= max(1, min(limit, 500)):
                                return matches
                if visited_files >= _MAX_SEARCH_FILES:
                    return matches
        return matches

    def write_file(self, path: str, content: str) -> dict[str, str]:
        target = self.resolve(path)
        if len(content.encode("utf-8")) > _MAX_TEXT_BYTES:
            raise ValueError("Workspace text files are limited to 1 MB.")
        if target.exists() and not target.is_file():
            raise ValueError("The requested workspace path is not a file.")
        old_content = target.read_text(encoding="utf-8") if target.exists() else ""
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="")
        relative = target.relative_to(self.root).as_posix()
        return {
            "path": relative,
            "content": content,
            "diff": "".join(
                difflib.unified_diff(
                    old_content.splitlines(keepends=True),
                    content.splitlines(keepends=True),
                    fromfile=f"a/{relative}" if old_content else "/dev/null",
                    tofile=f"b/{relative}",
                )
            ),
        }

    def patch_file(self, path: str, old_text: str, new_text: str) -> dict[str, str]:
        if not old_text:
            raise ValueError("Patch search text cannot be empty.")
        current = self.read_file(path, max_chars=_MAX_TEXT_BYTES)["content"]
        occurrences = current.count(old_text)
        if occurrences != 1:
            raise ValueError(f"Patch text must match exactly once; found {occurrences} matches.")
        return self.write_file(path, current.replace(old_text, new_text, 1))

    @staticmethod
    def _is_protected_name(name: str) -> bool:
        return name.casefold().startswith(_PROTECTED_NAME_PREFIXES)
