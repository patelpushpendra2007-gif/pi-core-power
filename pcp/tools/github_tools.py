"""Safe read-only GitHub CLI (gh) inspection tool for PCP 6.1."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
from typing import Any

from pcp.tools.base import BaseTool, ToolResult

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_ALLOWED_ACTIONS = frozenset({"repo_view", "prs", "issues", "runs", "pr_view", "issue_view"})
_SECRET_KEY_RE = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL)", re.I)


def _sanitized_env() -> dict[str, str]:
    """Pass through standard env while keeping unrelated API keys out of subprocesses."""
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        if k in {"GH_TOKEN", "GITHUB_TOKEN"}:
            env[k] = v
            continue
        if _SECRET_KEY_RE.search(k):
            continue
        env[k] = v
    return env


class GitHubInspectTool(BaseTool):
    """Inspect GitHub repositories, PRs, issues, and CI runs via the official `gh` CLI (read-only)."""

    name = "github_inspect"
    category = "workspace"
    description = (
        "Read-only GitHub inspection via the local `gh` CLI: view repo info, list PRs, list issues, "
        "list GitHub Actions runs, or inspect a single PR/issue by number."
    )
    parameters_schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["repo_view", "prs", "issues", "runs", "pr_view", "issue_view"],
            },
            "repo": {"type": "string", "description": "Repository in owner/repo format"},
            "number": {"type": "integer", "description": "PR or issue number (for pr_view/issue_view)"},
            "limit": {"type": "integer", "default": 10},
        },
        "required": ["action", "repo"],
    }

    async def execute(
        self,
        action: str = "repo_view",
        repo: str = "",
        number: int | None = None,
        limit: int = 10,
        **_: Any,
    ) -> ToolResult:
        act = (action or "").strip().lower()
        target_repo = (repo or "").strip()
        if act not in _ALLOWED_ACTIONS:
            return ToolResult(success=False, error=f"Unsupported action '{action}'.")
        if not _REPO_RE.fullmatch(target_repo):
            return ToolResult(success=False, error="Repository must be in 'owner/repo' format.")
        gh_bin = shutil.which("gh")
        if not gh_bin:
            return ToolResult(success=False, error="GitHub CLI (`gh`) is not installed on this machine.")

        safe_limit = str(max(1, min(30, int(limit or 10))))
        if act == "repo_view":
            args = [gh_bin, "repo", "view", target_repo, "--json", "nameWithOwner,description,defaultBranchRef,stargazerCount,openIssuesCount,url"]
        elif act == "prs":
            args = [gh_bin, "pr", "list", "-R", target_repo, "--limit", safe_limit, "--json", "number,title,state,author,url"]
        elif act == "issues":
            args = [gh_bin, "issue", "list", "-R", target_repo, "--limit", safe_limit, "--json", "number,title,state,author,url"]
        elif act == "runs":
            args = [gh_bin, "run", "list", "-R", target_repo, "--limit", safe_limit, "--json", "databaseId,displayTitle,status,conclusion,headBranch,url"]
        elif act == "pr_view":
            if not number or int(number) <= 0:
                return ToolResult(success=False, error="'number' (positive integer) is required for pr_view.")
            args = [gh_bin, "pr", "view", str(int(number)), "-R", target_repo, "--json", "number,title,state,body,url,files"]
        else:
            if not number or int(number) <= 0:
                return ToolResult(success=False, error="'number' (positive integer) is required for issue_view.")
            args = [gh_bin, "issue", "view", str(int(number)), "-R", target_repo, "--json", "number,title,state,body,url,labels"]

        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=_sanitized_env(),
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=15)
        except TimeoutError:
            return ToolResult(success=False, error="GitHub CLI inspection timed out after 15 seconds.")
        except Exception as exc:
            return ToolResult(success=False, error=f"Failed to run `gh`: {exc}")

        out = stdout.decode("utf-8", errors="replace").strip()
        err = stderr.decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            return ToolResult(success=False, error=err or f"`gh` exited with code {proc.returncode}.")
        return ToolResult(success=True, text=out[:12000], data={"repo": target_repo, "action": act})
