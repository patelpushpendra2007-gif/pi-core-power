"""Workspace-safe file tools shared by agents and the Web Studio."""

from __future__ import annotations

from typing import Any

from pcp.tools.base import BaseTool, ToolResult
from pcp.workspace.commands import CommandExecutor
from pcp.workspace.service import WorkspaceService


class WorkspaceTool(BaseTool):
    """Base adapter that exposes WorkspaceService methods to the tool registry."""

    method_name = ""

    def __init__(self, workspace: WorkspaceService) -> None:
        self.workspace = workspace

    async def execute(self, **kwargs: Any) -> ToolResult:
        result = getattr(self.workspace, self.method_name)(**kwargs)
        return ToolResult(success=True, text=str(result), data=result)


class WorkspaceListFilesTool(WorkspaceTool):
    name = "list_files"
    category = "workspace"
    method_name = "list_files"
    description = "List files and directories under the configured workspace root."
    parameters_schema = {
        "type": "object",
        "properties": {"path": {"type": "string", "default": "."}},
    }


class WorkspaceReadFileTool(WorkspaceTool):
    name = "read_file"
    category = "workspace"
    method_name = "read_file"
    description = "Read a UTF-8 text file inside the configured workspace."
    parameters_schema = {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    }


class WorkspaceSearchCodeTool(WorkspaceTool):
    name = "search_code"
    category = "workspace"
    method_name = "search_code"
    description = "Search text files inside the configured workspace."
    parameters_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "path": {"type": "string", "default": "."},
            "limit": {"type": "integer", "default": 100},
        },
        "required": ["query"],
    }


class WorkspaceWriteFileTool(WorkspaceTool):
    name = "write_file"
    category = "workspace"
    method_name = "write_file"
    description = "Write a UTF-8 text file inside the configured workspace and return its unified diff."
    parameters_schema = {
        "type": "object",
        "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
        "required": ["path", "content"],
    }


class WorkspacePatchFileTool(WorkspaceTool):
    name = "patch_file"
    category = "workspace"
    method_name = "patch_file"
    description = "Replace one exact text occurrence inside a workspace file and return its unified diff."
    parameters_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "old_text": {"type": "string"},
            "new_text": {"type": "string"},
        },
        "required": ["path", "old_text", "new_text"],
    }


class WorkspaceTerminalTool(BaseTool):
    name = "workspace_terminal"
    category = "workspace"
    description = (
        "Run a terminal command in the workspace (PowerShell on Windows, bash elsewhere). Inspection commands run automatically; "
        "all other commands require explicit approval."
    )
    parameters_schema = {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    }

    def __init__(self, executor: CommandExecutor) -> None:
        self.executor = executor

    async def execute(self, command: str = "", **_: Any) -> ToolResult:
        result = await self.executor.execute(command)
        return ToolResult(
            success=result["status"] in {"completed", "approval_required"},
            text=str(result.get("output") or result.get("message") or result.get("error")),
            data=result,
            error=result.get("error", ""),
        )
