"""Base interfaces for PCP 6.1 plugin tools."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field

from pcp.core.types import SourceCitation


class ToolResult(BaseModel):
    """Standardized return payload from every PCP tool."""

    success: bool = True
    text: str = ""
    data: Any = None
    error: str = ""
    artifacts: list[str] = Field(default_factory=list)
    sources: list[SourceCitation] = Field(default_factory=list)


class BaseTool(ABC):
    """Abstract contract for all built-in and dynamically loaded plugins."""

    name: str = "base_tool"
    category: str = "general"
    description: str = ""
    parameters_schema: dict[str, Any] = {}

    @abstractmethod
    async def execute(self, **kwargs: Any) -> ToolResult:
        """Execute the tool with keyword arguments matching parameters_schema."""

    def spec(self) -> dict[str, Any]:
        """Return JSON-serializable metadata for UI, CLI, and LLM tool planning."""
        return {
            "name": self.name,
            "category": self.category,
            "description": self.description,
            "parameters": self.parameters_schema,
        }
