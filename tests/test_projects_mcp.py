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
