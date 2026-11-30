"""Example custom plugin demonstrating PCP 6.1 plugin auto-discovery."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pcp.tools.base import BaseTool, ToolResult


class WorldClockPlugin(BaseTool):
    """Returns current UTC and India Standard Time (IST) timestamps."""

    name = "world_clock"
    category = "utility"
    description = "Get current exact UTC and IST timestamps without external calls."
    parameters_schema = {"type": "object", "properties": {}}

    async def execute(self, **_: Any) -> ToolResult:
        utc_now = datetime.now(timezone.utc)
        return ToolResult(
            success=True,
            text=f"UTC: {utc_now.strftime('%Y-%m-%d %H:%M:%S UTC')}",
            data={"utc_iso": utc_now.isoformat()},
        )


def register_plugins(registry: Any) -> None:
    """Entry point discovered automatically by ToolRegistry.discover_plugins()."""
    registry.register(WorldClockPlugin())
