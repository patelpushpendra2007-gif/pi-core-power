"""An MCP server that lends PCP's skills and CTF helpers to other tools, such as Kilo Code.

It never exposes the terminal, the sandbox, memory or API keys.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from pcp.config.loader import load_config
from pcp.extensions.state import ExtensionState
from pcp.skills.manager import SkillManager
from pcp.tools.base import BaseTool
from pcp.tools.ctf_tools import CTFDecodeTool, CTFRSATool, FileTriageTool, HashIdentifyTool
from pcp.workspace.service import WorkspaceService


def build_server(workspace: Path | None = None) -> FastMCP:
    config = load_config()
    if workspace is not None:
        os.environ["PCP_WORKSPACE_ROOT"] = str(workspace.expanduser().resolve())
    state = ExtensionState(config.resolve_path(config.settings.system.data_dir) / "extensions.json")
    skills = SkillManager(config, state)
    server = FastMCP("pi-core-power")

    @server.tool()
    def list_skills() -> str:
        """List the skills you can load, with what each one is for."""
        return skills.catalog()

    @server.tool()
    def load_skill(name: str) -> str:
        """Read the full instructions of one skill."""
        skill = skills.get(name)
        if skill is None:
            raise ValueError(f"Skill '{name}' was not found.")
        return skill.body

    @server.tool()
    async def ctf_decode(text: str, method: str = "auto", key: str = "", input_is_hex: bool = False) -> str:
        """Peel common encodings and simple ciphers. method is auto, vigenere or xor; the last two need a key."""
        return await _run(CTFDecodeTool(), text=text, method=method, key=key, input_is_hex=input_is_hex)

    @server.tool()
    async def hash_identify(value: str) -> str:
        """Say which hash types a string could be."""
        return await _run(HashIdentifyTool(), value=value)

    @server.tool()
    async def ctf_rsa(n: str, e: str, c: str, p: str = "0") -> str:
        """Try the standard weaknesses of textbook RSA puzzles. Numbers are decimal or 0x hex."""
        return await _run(CTFRSATool(), n=n, e=e, c=c, p=p)

    @server.tool()
    async def file_triage(path: str) -> str:
        """Type, hashes, entropy, embedded files and strings of a challenge file inside the project."""
        return await _run(FileTriageTool(WorkspaceService(config)), path=path)

    return server


async def _run(tool: BaseTool, **arguments: Any) -> str:
    result = await tool.execute(**arguments)
    if not result.success:
        raise ValueError(result.error or "The tool failed.")
    return result.text


def run(workspace: Path | None = None) -> None:
    build_server(workspace).run()
