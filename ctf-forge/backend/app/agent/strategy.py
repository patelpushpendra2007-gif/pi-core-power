"""Rule: after 3 failures with one approach, the agent must change strategy."""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field

MAX_FAILURES = 3


def normalise(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()


def skeleton(command: str) -> str:
    """The command without numbers and spacing, so retries with a tweaked constant count as one."""
    return re.sub(r"\s+", " ", re.sub(r"(?:0x[0-9a-f]+|\d+)", "N", command.strip().lower()))[:300]


@dataclass
class StrategyTracker:
    failures: Counter[str] = field(default_factory=Counter)
    seen_outputs: list[str] = field(default_factory=list)

    def keys(self, approach: str, command: str) -> list[str]:
        return [k for k in (f"a:{normalise(approach)}" if normalise(approach) else "", f"c:{skeleton(command)}") if k]

    def blocked(self, approach: str, command: str) -> str | None:
        for key in self.keys(approach, command):
            if self.failures[key] >= MAX_FAILURES:
                what = f"The approach “{approach}”" if key.startswith("a:") else "This command"
                return (f"STRATEGY SWITCH REQUIRED: {what} has failed {MAX_FAILURES} times and is now blocked. "
                        "State what the failures rule out, then try a different idea with a new `approach` name.")
        return None

    def record(self, approach: str, command: str, ok: bool, output: str) -> str | None:
        """Count the result. Returns a message when this failure used up the approach."""
        digest = hashlib.sha1(output.strip().encode(), usedforsecurity=False).hexdigest()
        useful = ok and bool(output.strip()) and digest not in self.seen_outputs
        self.seen_outputs = [*self.seen_outputs, digest][-200:]
        keys = self.keys(approach, command)
        if useful:
            for key in keys:
                self.failures.pop(key, None)
            return None
        for key in keys:
            self.failures[key] += 1
        return self.blocked(approach, command)
