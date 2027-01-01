"""Plugin-based Tool Registry with dynamic plugin auto-discovery."""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import json
import os
import time
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from pcp.brain.manager import BrainManager
from pcp.config.loader import PCPConfig
from pcp.core.access import tool_allowed
from pcp.core.types import ToolCallTrace
from pcp.tools.api_connector import APIConnectorTool
from pcp.tools.base import BaseTool, ToolResult
from pcp.tools.code_meta import NemotronCodeTool
from pcp.tools.ctf_tools import (
    CTFCipherTool,
    CTFDecodeTool,
    CTFPatternScanTool,
    CTFRSATool,
    CTFWebAnalyzeTool,
    FileTriageTool,
    HashIdentifyTool,
    JWTInspectTool,
)
from pcp.tools.web_tools import WebReadTool, WebSearchTool

_EXTERNAL_TOOL_TIMEOUT_SECONDS = 3.0
_BROWSER_TOOL_TIMEOUT_SECONDS = 25.0
_TOOL_CACHE_TTL_SECONDS = 30.0
_TOOL_CACHE_MAX_ENTRIES = 256
_CACHEABLE_TOOLS = {"web_search", "web_read", "api_connector"}


class ToolRegistry:
    """Central plugin registry supporting built-in tools and external plugin modules."""

    def __init__(
        self,
        *,
        external_timeout_seconds: float | None = None,
        browser_timeout_seconds: float | None = None,
    ) -> None:
        self._tools: dict[str, BaseTool] = {}
        self._result_cache: dict[str, tuple[float, ToolResult]] = {}
        self._external_timeout_seconds = external_timeout_seconds
        self._browser_timeout_seconds = browser_timeout_seconds

    def register(self, tool: BaseTool) -> None:
        self._tools[tool.name] = tool

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)

    def get(self, name: str) -> BaseTool | None:
        return self._tools.get(name)

    def list_tools(self) -> list[dict[str, Any]]:
        return [tool.spec() for tool in self._tools.values()]

    def available_tools(self) -> list[dict[str, Any]]:
        """Tools the current caller may use."""
        return [tool.spec() for tool in self._tools.values() if tool_allowed(tool.category)]

    def tool_names(self) -> list[str]:
        return list(self._tools.keys())

    async def invoke(self, name: str, **kwargs: Any) -> tuple[ToolResult, ToolCallTrace]:
        start = time.perf_counter()
        tool = self._tools.get(name)
        if tool is None:
            res = ToolResult(success=False, error=f"Tool '{name}' is not registered.")
            trace = ToolCallTrace(
                tool_name=name,
                arguments=kwargs,
                success=False,
                error=res.error,
                duration_ms=int((time.perf_counter() - start) * 1000),
            )
            return res, trace

        if not tool_allowed(tool.category):
            res = ToolResult(success=False, error=f"Tool '{name}' is only available to the signed-in owner.")
            return res, self._make_trace(name, kwargs, res, 0)

        cache_key = self._cache_key(name, kwargs) if name in _CACHEABLE_TOOLS else None
        if cache_key is not None:
            cached = self._get_cached_result(cache_key)
            if cached is not None:
                return cached, self._make_trace(name, kwargs, cached, 0)

        timeout_s: float | None = None
        if tool.category in {"web", "api"}:
            timeout_s = (
                self._external_timeout_seconds
                if self._external_timeout_seconds is not None
                else _EXTERNAL_TOOL_TIMEOUT_SECONDS
            )
        elif tool.category == "browser":
            timeout_s = (
                self._browser_timeout_seconds
                if self._browser_timeout_seconds is not None
                else _BROWSER_TOOL_TIMEOUT_SECONDS
            )

        try:
            if timeout_s is not None:
                res = await asyncio.wait_for(
                    tool.execute(**kwargs),
                    timeout=timeout_s,
                )
            else:
                res = await tool.execute(**kwargs)
        except TimeoutError:
            res = ToolResult(
                success=False,
                error=f"Tool '{name}' timed out after {timeout_s:g} seconds.",
            )
        except Exception as exc:
            res = ToolResult(success=False, error=f"Unhandled error in tool '{name}': {exc}")

        elapsed_ms = int((time.perf_counter() - start) * 1000)
        if cache_key is not None and res.success:
            self._cache_result(cache_key, res)
        trace = self._make_trace(name, kwargs, res, elapsed_ms)
        return res, trace

    @staticmethod
    def _cache_key(name: str, kwargs: dict[str, Any]) -> str:
        return f"{name}:{json.dumps(kwargs, sort_keys=True, default=str, separators=(',', ':'))}"

    def _get_cached_result(self, cache_key: str) -> ToolResult | None:
        now = time.monotonic()
        cached = self._result_cache.get(cache_key)
        if cached is None:
            return None
        expires_at, result = cached
        if expires_at <= now:
            del self._result_cache[cache_key]
            return None
        return result.model_copy(deep=True)

    def _cache_result(self, cache_key: str, result: ToolResult) -> None:
        now = time.monotonic()
        expired_keys = [
            key for key, (expires_at, _) in self._result_cache.items() if expires_at <= now
        ]
        for key in expired_keys:
            del self._result_cache[key]
        if len(self._result_cache) >= _TOOL_CACHE_MAX_ENTRIES:
            oldest = min(self._result_cache, key=lambda key: self._result_cache[key][0])
            del self._result_cache[oldest]
        self._result_cache[cache_key] = (now + _TOOL_CACHE_TTL_SECONDS, result.model_copy(deep=True))

    @staticmethod
    def _make_trace(name: str, kwargs: dict[str, Any], result: ToolResult, duration_ms: int) -> ToolCallTrace:
        return ToolCallTrace(
            tool_name=name,
            arguments={key: _safe_preview(value) for key, value in kwargs.items()},
            success=result.success,
            output_preview=(result.text or "")[:300],
            error=result.error,
            duration_ms=duration_ms,
            artifacts=list(result.artifacts),
        )

    def discover_plugins(self, plugins_dir: Path) -> list[str]:
        """Discover and register plugins from Python files in plugins/ and package entry_points."""
        loaded: list[str] = []

        if plugins_dir.exists() and plugins_dir.is_dir():
            for file_path in sorted(plugins_dir.glob("*.py")):
                if file_path.name.startswith("_"):
                    continue
                spec = importlib.util.spec_from_file_location(f"pcp_plugin_{file_path.stem}", file_path)
                if not spec or not spec.loader:
                    continue
                module = importlib.util.module_from_spec(spec)
                try:
                    spec.loader.exec_module(module)
                    if hasattr(module, "register_plugins") and callable(module.register_plugins):
                        module.register_plugins(self)
                        loaded.append(file_path.name)
                        continue
                    for _, obj in inspect.getmembers(module, inspect.isclass):
                        if issubclass(obj, BaseTool) and obj is not BaseTool:
                            self.register(obj())
                            loaded.append(f"{file_path.name}:{obj.__name__}")
                except Exception:
                    continue

        try:
            for ep in entry_points(group="pcp.plugins"):
                plugin_obj = ep.load()
                if callable(plugin_obj):
                    inst = plugin_obj()
                    if isinstance(inst, BaseTool):
                        self.register(inst)
                        loaded.append(ep.name)
        except Exception:
            pass

        return loaded


def build_default_registry(
    config: PCPConfig,
    brain: BrainManager,
    workspace: WorkspaceService | None = None,
    command_executor: CommandExecutor | None = None,
) -> ToolRegistry:
    """Create the default ToolRegistry populated with all 7 core categories + plugins."""
    from pcp.tools.python_sandbox import PythonSandboxTool
    from pcp.tools.workspace_tools import (
        WorkspaceListFilesTool,
        WorkspacePatchFileTool,
        WorkspaceReadFileTool,
        WorkspaceSearchCodeTool,
        WorkspaceTerminalTool,
        WorkspaceWriteFileTool,
    )
    from pcp.workspace.commands import CommandExecutor
    from pcp.workspace.service import WorkspaceService

    registry = ToolRegistry(
        external_timeout_seconds=float(config.settings.web.page_read_timeout_seconds),
        browser_timeout_seconds=float(config.settings.browser.action_timeout_seconds),
    )
    workspace_service = workspace or WorkspaceService(config)
    terminal_executor = command_executor or CommandExecutor(workspace_service)
    tools: list[BaseTool] = [
        WebSearchTool(config),
        WebReadTool(config),
        PythonSandboxTool(config),
        APIConnectorTool(config),
        WorkspaceListFilesTool(workspace_service),
        WorkspaceReadFileTool(workspace_service),
        WorkspaceSearchCodeTool(workspace_service),
        WorkspaceWriteFileTool(workspace_service),
        WorkspacePatchFileTool(workspace_service),
        WorkspaceTerminalTool(terminal_executor),
        CTFDecodeTool(),
        CTFCipherTool(),
        JWTInspectTool(),
        CTFPatternScanTool(),
        CTFWebAnalyzeTool(),
        CTFRSATool(),
        HashIdentifyTool(),
        FileTriageTool(workspace_service),
        NemotronCodeTool(),
    ]

    # Reading attachments needs no heavy packages, so it works on Vercel too. PDF, Word and Excel
    # readers load their libraries only when such a file arrives.
    from pcp.tools.file_tools import FileReaderTool
    from pcp.tools.github_tools import GitHubInspectTool
    from pcp.tools.image_tools import ImageUnderstandTool
    from pcp.tools.subagent_tools import SpawnSubagentsTool

    tools.extend(
        [
            FileReaderTool(config),
            ImageUnderstandTool(config, brain),
            SpawnSubagentsTool(brain),
            GitHubInspectTool(),
        ]
    )

    if not os.environ.get("VERCEL"):
        from pcp.tools.browser_tools import (
            BrowserAuditTool,
            BrowserCloseTool,
            BrowserInteractTool,
            BrowserOpenTool,
            BrowserScreenshotTool,
            BrowserSessionManager,
        )
        from pcp.tools.file_tools import FileWriterTool
        from pcp.tools.image_tools import ImageGenerateTool
        from pcp.tools.math_solver import MathSolverTool
        from pcp.tools.voice_tools import VoiceSTTTool, VoiceTTSTool

        browser_manager = BrowserSessionManager(config)
        tools.extend(
            [
                FileWriterTool(config),
                MathSolverTool(),
                ImageGenerateTool(config, brain),
                VoiceSTTTool(brain),
                VoiceTTSTool(config, brain),
                BrowserOpenTool(browser_manager),
                BrowserInteractTool(browser_manager),
                BrowserScreenshotTool(browser_manager),
                BrowserAuditTool(browser_manager),
                BrowserCloseTool(browser_manager),
            ]
        )

    for tool in tools:
        registry.register(tool)

    registry.discover_plugins(config.resolve_path(config.settings.system.plugins_dir))
    return registry


def _safe_preview(val: Any) -> Any:
    if isinstance(val, str) and len(val) > 160:
        return val[:160] + "..."
    return val
