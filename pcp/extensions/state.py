"""Remembers which skills and plugins are switched on."""

from __future__ import annotations

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)


class ExtensionState:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._data: dict[str, dict[str, bool]] = {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            logger.warning("Ignoring unreadable extension settings %s: %s", path, exc)
            return
        if isinstance(raw, dict):
            self._data = {
                kind: {str(name): bool(on) for name, on in names.items()}
                for kind, names in raw.items()
                if isinstance(names, dict)
            }

    def get(self, kind: str, name: str, default: bool) -> bool:
        return self._data.get(kind, {}).get(name, default)

    def set(self, kind: str, name: str, enabled: bool) -> None:
        self._data.setdefault(kind, {})[name] = enabled
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self._data, indent=2, sort_keys=True), encoding="utf-8")
        temporary.replace(self.path)
