"""MCP client lifecycle, tool registration, and approval for non-read-only calls."""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import re
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pcp.config.loader import PCPConfig
from pcp.tools.base import BaseTool, ToolResult
from pcp.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)
_APPROVAL_TIMEOUT_SECONDS = 300


class MCPClientManager:
    """Starts configured MCP clients and exposes their tools through ToolRegistry."""

    def __init__(self, config: PCPConfig, registry: ToolRegistry) -> None:
        self.config = config
        self.registry = registry
        self._exit_stack = AsyncExitStack()
        self._sessions: dict[str, Any] = {}
        self._server_status: dict[str, dict[str, Any]] = {}
        self._approvals: dict[str, dict[str, Any]] = {}
        self._approval_futures: dict[str, asyncio.Future[bool]] = {}
        self._approval_callback: contextvars.ContextVar[Any] = contextvars.ContextVar(
            "mcp_approval_callback",
            default=None,
        )
        self._connected = False

    async def connect_all(self) -> None:
        if self._connected:
            return
        self._connected = True
        config_path = self.config.root_dir / "config" / "mcp_servers.json"
        if not config_path.exists():
            return
        try:
            payload = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self._server_status["config"] = {"connected": False, "error": str(exc)}
            logger.error("Could not load MCP server config %s: %s", config_path, exc)
            return
        servers = payload.get("servers", [])
        if not isinstance(servers, list):
            self._server_status["config"] = {
                "connected": False,
                "error": "The 'servers' property must be a list.",
            }
            return

        await self._exit_stack.__aenter__()
        for definition in servers:
            if not isinstance(definition, dict):
                self._server_status[f"server-{len(self._server_status) + 1}"] = {
                    "connected": False,
                    "error": "Server configuration must be a JSON object.",
                }
                continue
            name = str(definition.get("name", "")).strip()
            if not name or name in self._server_status:
                self._server_status[name or f"server-{len(self._server_status) + 1}"] = {
                    "connected": False,
                    "error": "Each MCP server needs a unique non-empty name.",
                }
                continue
            if definition.get("enabled", True) is False:
                self._server_status[name] = {
                    "connected": False,
                    "enabled": False,
                    "transport": definition.get("transport", "stdio"),
                    "tools": [],
                    "error": "",
                }
                continue
            try:
                session = await self._connect_server(definition)
                self._sessions[name] = session
                tool_result = await asyncio.wait_for(session.list_tools(), timeout=20)
                registered: list[str] = []
                for tool in tool_result.tools:
                    adapter = _MCPTool(self, name, tool)
                    if self.registry.get(adapter.name) is not None:
                        raise ValueError(f"Duplicate registered MCP tool name: {adapter.name}")
                    self.registry.register(adapter)
                    registered.append(adapter.name)
                self._server_status[name] = {
                    "connected": True,
                    "transport": definition.get("transport", "stdio"),
                    "tools": registered,
                    "error": "",
                }
            except (RuntimeError, ValueError, FileNotFoundError) as exc:
                self._server_status[name] = {
                    "connected": False,
                    "transport": definition.get("transport", "stdio"),
                    "tools": [],
                    "error": str(exc),
                }
                logger.warning("Skipping MCP server %s: %s", name, exc)
            except Exception as exc:
                self._server_status[name] = {
                    "connected": False,
                    "transport": definition.get("transport", "stdio"),
                    "tools": [],
                    "error": str(exc),
                }
                logger.exception("Could not connect configured MCP server %s", name)

    async def _connect_server(self, definition: dict[str, Any]) -> Any:
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.sse import sse_client
            from mcp.client.stdio import stdio_client
            from mcp.client.streamable_http import streamable_http_client
        except ImportError as exc:
            raise RuntimeError("MCP servers require the optional 'mcp' package.") from exc

        transport = str(definition.get("transport", "stdio")).casefold()
        if transport == "stdio":
            command = str(definition.get("command", "")).strip()
            if not command:
                raise ValueError("stdio MCP servers require a command.")
            env = _resolve_env(definition.get("env", {}))
            parameters = StdioServerParameters(
                command=command,
                args=[str(arg) for arg in definition.get("args", [])],
                env=env,
                cwd=str(self.config.root_dir),
            )
            read_stream, write_stream = await self._exit_stack.enter_async_context(stdio_client(parameters))
        elif transport in {"http", "streamable-http"}:
            url = str(definition.get("url", "")).strip()
            if not url.startswith(("http://", "https://")):
                raise ValueError("HTTP MCP servers require an http:// or https:// URL.")
            headers = _resolve_env(definition.get("headers", {}))
            read_stream, write_stream, _ = await self._exit_stack.enter_async_context(
                streamable_http_client(url, headers=headers)
            )
        elif transport == "sse":
            url = str(definition.get("url", "")).strip()
            if not url.startswith(("http://", "https://")):
                raise ValueError("SSE MCP servers require an http:// or https:// URL.")
            headers = _resolve_env(definition.get("headers", {}))
            read_stream, write_stream = await self._exit_stack.enter_async_context(
                sse_client(url, headers=headers)
            )
        else:
            raise ValueError(f"Unsupported MCP transport '{transport}'.")

        session = ClientSession(read_stream, write_stream)
        await self._exit_stack.enter_async_context(session)
        await asyncio.wait_for(session.initialize(), timeout=15)
        return session

    def set_approval_callback(self, callback: Any) -> contextvars.Token[Any]:
        return self._approval_callback.set(callback)

    def reset_approval_callback(self, token: contextvars.Token[Any]) -> None:
        self._approval_callback.reset(token)

    async def invoke(self, server_name: str, tool_name: str, arguments: dict[str, Any], read_only: bool) -> ToolResult:
        session = self._sessions.get(server_name)
        if session is None:
            return ToolResult(success=False, error=f"MCP server '{server_name}' is not connected.")
        if not read_only:
            callback = self._approval_callback.get()
            if callback is None:
                return ToolResult(
                    success=False,
                    text="MCP tool requires approval before execution.",
                    data={"status": "approval_required"},
                    error="MCP tool requires explicit approval.",
                )
            approval_id = uuid4().hex
            future = asyncio.get_running_loop().create_future()
            record = {
                "approval_id": approval_id,
                "server": server_name,
                "tool": tool_name,
                "arguments": arguments,
                "status": "approval_required",
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self._approvals[approval_id] = record
            self._approval_futures[approval_id] = future
            try:
                await callback({"event": "mcp_approval", "approval": dict(record)})
                approved = await asyncio.wait_for(
                    asyncio.shield(future),
                    timeout=_APPROVAL_TIMEOUT_SECONDS,
                )
            except TimeoutError:
                self._approvals.pop(approval_id, None)
                self._approval_futures.pop(approval_id, None)
                return ToolResult(success=False, error="MCP tool approval expired.")
            except BaseException:
                self._approvals.pop(approval_id, None)
                self._approval_futures.pop(approval_id, None)
                raise
            if not approved:
                record["status"] = "rejected"
                return ToolResult(success=False, text="MCP tool call was rejected.", data=dict(record))
            record["status"] = "approved"

        try:
            result = await asyncio.wait_for(
                session.call_tool(tool_name, arguments=arguments),
                timeout=60,
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"MCP tool call failed: {exc}")

        output = "\n".join(
            str(getattr(block, "text", ""))
            for block in result.content
            if getattr(block, "text", None)
        )
        structured = getattr(result, "structuredContent", None)
        if structured is not None:
            output = output or json.dumps(structured, ensure_ascii=False)
        return ToolResult(
            success=not result.isError,
            text=output,
            data={"server": server_name, "tool": tool_name},
            error=output if result.isError else "",
        )

    async def decide_approval(self, approval_id: str, approved: bool) -> dict[str, Any]:
        record = self._approvals.get(approval_id)
        future = self._approval_futures.pop(approval_id, None)
        if record is None or future is None or future.done():
            raise ValueError("MCP approval request was not found or has expired.")
        record["status"] = "approved" if approved else "rejected"
        future.set_result(approved)
        return {key: value for key, value in record.items() if key != "created_at"}

    def status(self) -> dict[str, Any]:
        return {"servers": [dict(name=name, **info) for name, info in self._server_status.items()]}

    async def close(self) -> None:
        await self._exit_stack.aclose()
        self._sessions.clear()
        self._connected = False


class _MCPTool(BaseTool):
    category = "mcp"

    def __init__(self, manager: MCPClientManager, server_name: str, tool: Any) -> None:
        self.manager = manager
        self.server_name = server_name
        self.tool_name = str(tool.name)
        self.name = f"mcp_{_slug(server_name)}_{_slug(self.tool_name)}"
        self.description = str(getattr(tool, "description", "") or f"MCP tool {self.tool_name}")
        self.parameters_schema = dict(getattr(tool, "inputSchema", {}) or {"type": "object"})
        annotations = getattr(tool, "annotations", None)
        self.read_only = bool(getattr(annotations, "readOnlyHint", False))

    async def execute(self, **kwargs: Any) -> ToolResult:
        return await self.manager.invoke(
            self.server_name,
            self.tool_name,
            kwargs,
            read_only=self.read_only,
        )


def _resolve_env(values: Any) -> dict[str, str]:
    if not isinstance(values, dict):
        raise ValueError("MCP env and headers must be JSON objects.")
    resolved: dict[str, str] = {}
    pattern = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")
    for key, raw_value in values.items():
        value = str(raw_value)
        match = pattern.fullmatch(value)
        if match:
            value = os.getenv(match.group(1), "")
            if not value:
                raise ValueError(f"Required MCP environment variable '{match.group(1)}' is unset.")
        resolved[str(key)] = value
    return resolved


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower() or "tool"
