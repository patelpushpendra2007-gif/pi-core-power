from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from pcp.mcp_client import MCPClientManager, _MCPTool
from pcp.projects import ProjectManager
from pcp.tools.registry import ToolRegistry


def test_project_documents_are_indexed_in_isolated_collections(isolated_config) -> None:
    manager = ProjectManager(isolated_config)
    first = manager.create_project("Orion", "Use the reference documents.")
    second = manager.create_project("Nova")

    indexed = manager.ingest_file(
        first["id"],
        "architecture.md",
        b"The API gateway validates signed session tokens before routing requests.",
    )
    assert indexed["document"]["chunks"] == 1
    results = manager.retrieve(first["id"], "How does the gateway validate sessions?")
    assert results and "signed session tokens" in results[0]["content"]
    assert manager.retrieve(second["id"], "signed session tokens") == []
    assert first["collection"] != second["collection"]

    manager.ingest_file(first["id"], "architecture.md", b"The gateway now validates OAuth access tokens.")
    updated = manager.retrieve(first["id"], "What kind of tokens does the gateway validate?")
    assert updated and "OAuth access tokens" in updated[0]["content"]
    assert "signed session tokens" not in updated[0]["content"]
    manager.delete_project(second["id"])
    try:
        manager.get_project(second["id"])
    except ValueError:
        pass
    else:
        raise AssertionError("Deleted project should not remain available.")


def test_project_upload_rejects_traversal_and_unsupported_types(isolated_config) -> None:
    manager = ProjectManager(isolated_config)
    project = manager.create_project("Safety")
    for filename in ("../.env", "sample.exe"):
        try:
            manager.ingest_file(project["id"], filename, b"secret")
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected upload rejection for {filename}")


async def test_mcp_tool_registration_and_write_approval(isolated_config) -> None:
    registry = ToolRegistry()
    manager = MCPClientManager(isolated_config, registry)

    class _Session:
        async def call_tool(self, name, arguments=None):
            return SimpleNamespace(
                isError=False,
                content=[SimpleNamespace(text=f"{name}:{arguments['value']}")],
                structuredContent=None,
            )

    manager._sessions["sample"] = _Session()
    readonly = _MCPTool(
        manager,
        "sample",
        SimpleNamespace(
            name="lookup",
            description="Look up a value",
            inputSchema={"type": "object", "properties": {"value": {"type": "string"}}},
            annotations=SimpleNamespace(readOnlyHint=True),
        ),
    )
    registry.register(readonly)
    result, trace = await registry.invoke(readonly.name, value="42")
    assert result.success and result.text == "lookup:42"
    assert trace.success

    write_tool = _MCPTool(
        manager,
        "sample",
        SimpleNamespace(
            name="write_record",
            description="Write a record",
            inputSchema={"type": "object"},
            annotations=SimpleNamespace(readOnlyHint=False),
        ),
    )
    registry.register(write_tool)
    approval_events = []

    async def on_approval(event):
        approval_events.append(event)

    token = manager.set_approval_callback(on_approval)
    try:
        invocation = asyncio.create_task(registry.invoke(write_tool.name, value="record"))
        await asyncio.sleep(0)
        assert not invocation.done()
        approval = approval_events[0]["approval"]
        await manager.decide_approval(approval["approval_id"], approved=True)
        result, trace = await invocation
        assert result.success and result.text == "write_record:record"
        assert trace.success
    finally:
        manager.reset_approval_callback(token)
        await manager.close()


async def test_mcp_empty_configuration_is_a_clean_noop(isolated_config) -> None:
    config_path = isolated_config.root_dir / "config" / "mcp_servers.json"
    config_path.write_text(json.dumps({"servers": []}), encoding="utf-8")
    manager = MCPClientManager(isolated_config, ToolRegistry())
    await manager.connect_all()
    assert manager.status() == {"servers": []}
    await manager.close()


def test_project_index_falls_back_to_isolated_sqlite_vectors(isolated_config, monkeypatch) -> None:
    def unavailable_chroma(*_args, **_kwargs):
        raise RuntimeError("ChromaDB is unavailable")

    monkeypatch.setattr("pcp.projects.manager._make_chroma_collection", unavailable_chroma)
    manager = ProjectManager(isolated_config)
    first = manager.create_project("SQLite one")
    second = manager.create_project("SQLite two")

    manager.ingest_file(first["id"], "notes.md", b"Gateway uses signed session tokens.")
    manager.ingest_file(second["id"], "notes.md", b"Service uses OAuth access tokens.")

    first_results = manager.retrieve(first["id"], "What validates the gateway session?")
    assert first_results and "signed session tokens" in first_results[0]["content"]
    first_other_query = manager.retrieve(first["id"], "OAuth access tokens")
    second_results = manager.retrieve(second["id"], "OAuth access tokens")
    assert first_other_query and all(
        "OAuth access tokens" not in item["content"] for item in first_other_query
    )
    assert second_results and "OAuth access tokens" in second_results[0]["content"]

    manager.delete_project(first["id"])
    assert manager.retrieve(second["id"], "OAuth access tokens")


def test_mcp_config_registers_sarvam_without_hardcoded_secret() -> None:
    from pathlib import Path

    config_path = Path(__file__).resolve().parents[1] / "config" / "mcp_servers.json"
    raw = config_path.read_text(encoding="utf-8")
    assert "sk_" not in raw
    payload = json.loads(raw)
    servers = payload.get("servers", [])
    sarvam = next((item for item in servers if item.get("name") == "sarvam"), None)
    assert sarvam is not None
    assert sarvam["transport"] == "stdio"
    assert sarvam["command"] == "uvx"
    assert sarvam["args"] == ["sarvam-mcp"]
    assert sarvam["env"]["SARVAM_API_KEY"] == "${SARVAM_API_KEY}"


async def test_mcp_disabled_and_missing_env_are_skipped_cleanly(isolated_config, monkeypatch) -> None:
    monkeypatch.delenv("MISSING_MCP_TEST_KEY", raising=False)
    config_path = isolated_config.root_dir / "config" / "mcp_servers.json"
    config_path.write_text(
        json.dumps(
            {
                "servers": [
                    {
                        "name": "disabled_srv",
                        "transport": "stdio",
                        "command": "uvx",
                        "args": ["nope"],
                        "enabled": False,
                    },
                    {
                        "name": "missing_env_srv",
                        "transport": "stdio",
                        "command": "uvx",
                        "args": ["nope"],
                        "env": {"API_KEY": "${MISSING_MCP_TEST_KEY}"},
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    manager = MCPClientManager(isolated_config, ToolRegistry())
    await manager.connect_all()
    try:
        statuses = {item["name"]: item for item in manager.status()["servers"]}
        assert statuses["disabled_srv"]["connected"] is False
        assert statuses["disabled_srv"]["enabled"] is False
        assert statuses["disabled_srv"]["error"] == ""
        assert statuses["missing_env_srv"]["connected"] is False
        assert "MISSING_MCP_TEST_KEY" in statuses["missing_env_srv"]["error"]
    finally:
        await manager.close()

