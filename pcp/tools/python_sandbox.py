"""Isolated Python Code Execution Sandbox with AST guardrails & artifact capture."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from pcp.config.loader import PCPConfig
from pcp.safety.guard import validate_python_ast
from pcp.tools.base import BaseTool, ToolResult


_SECRET_ENV_PATTERNS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "AUTH")


def _process_limits(timeout: float) -> dict[str, Any]:
    """Cap CPU time, memory and file size where the operating system supports it."""
    if os.name != "posix":
        return {}
    import resource

    def apply() -> None:
        for kind, amount in (
            (resource.RLIMIT_CPU, int(timeout) + 1),
            (resource.RLIMIT_AS, 2 * 1024**3),
            (resource.RLIMIT_FSIZE, 50 * 1024**2),
            (resource.RLIMIT_CORE, 0),
        ):
            try:
                resource.setrlimit(kind, (amount, amount))
            except (OSError, ValueError):
                pass

    return {"preexec_fn": apply}


class PythonSandboxTool(BaseTool):
    """Execute Python snippets safely in an isolated subprocess directory."""

    name = "python_sandbox"
    category = "code"
    description = "Run Python in a separate process with a time limit, an import allowlist and no network modules. Write files by plain name."
    parameters_schema = {
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Python source code to execute"},
            "timeout_seconds": {"type": "integer", "default": 15},
        },
        "required": ["code"],
    }

    def __init__(self, config: PCPConfig) -> None:
        self.config = config

    async def execute(
        self,
        code: str = "",
        timeout_seconds: int | None = None,
        **_: Any,
    ) -> ToolResult:
        if not code.strip():
            return ToolResult(success=False, error="No Python code provided.")

        allow_net = self.config.settings.sandbox.allow_network
        if self.config.settings.safety.strict_sandbox_ast:
            verdict = validate_python_ast(code, allow_network=allow_net)
            if not verdict.allowed:
                return ToolResult(success=False, error=verdict.localized_refusal or verdict.reason)

        run_dir = self.config.resolve_path(self.config.settings.system.outputs_dir) / "sandbox" / str(uuid4())[:8]
        run_dir.mkdir(parents=True, exist_ok=True)
        script_path = run_dir / "sandbox_run.py"
        script_path.write_text(code, encoding="utf-8")

        ceiling = float(max(60, self.config.settings.sandbox.timeout_seconds))
        timeout = min(float(timeout_seconds or self.config.settings.sandbox.timeout_seconds), ceiling)
        max_chars = self.config.settings.sandbox.max_output_chars
        clean_env = self._sanitized_env()

        def _run() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, "-I", str(script_path)],
                cwd=str(run_dir),
                env=clean_env,
                capture_output=True,
                text=True,
                timeout=timeout,
                **_process_limits(timeout),
            )

        try:
            proc = await asyncio.to_thread(_run)
        except subprocess.TimeoutExpired:
            return ToolResult(
                success=False,
                error=f"Python sandbox timed out after {timeout:.0f} seconds.",
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"Sandbox execution failed: {exc}")

        stdout = (proc.stdout or "")[:max_chars]
        stderr = (proc.stderr or "")[:max_chars]

        artifacts = [
            str(p)
            for p in sorted(run_dir.iterdir())
            if p.is_file() and p.name != "sandbox_run.py"
        ]

        if proc.returncode != 0:
            err_msg = stderr.strip() or f"Exited with code {proc.returncode}"
            return ToolResult(
                success=False,
                text=f"STDOUT:\n{stdout}\n\nSTDERR:\n{stderr}".strip(),
                data={"returncode": proc.returncode, "stdout": stdout, "stderr": stderr},
                error=err_msg,
                artifacts=artifacts,
            )

        combined = stdout.strip() or "(Executed cleanly with no stdout output)"
        return ToolResult(
            success=True,
            text=combined,
            data={"returncode": proc.returncode, "stdout": stdout, "stderr": stderr},
            artifacts=artifacts,
        )

    @staticmethod
    def _sanitized_env() -> dict[str, str]:
        env: dict[str, str] = {"PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        for key in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE"):
            if key in os.environ:
                env[key] = os.environ[key]
        # Double-check no sensitive tokens leak
        for k in list(env.keys()):
            if any(marker in k.upper() for marker in _SECRET_ENV_PATTERNS):
                env.pop(k, None)
        return env
