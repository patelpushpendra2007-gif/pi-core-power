"""Tests for Nemotron-Pretraining-Code-v3 skill and offline nemotron_code_meta tool."""

from __future__ import annotations

import pytest

from pcp.core.access import Access, reset_access, set_access
from pcp.tools.code_meta import (
    LANGUAGES,
    build_pinned_raw_url,
    build_streaming_queries,
    detect_language_from_path,
)


def test_nemotron_language_catalog_and_detection() -> None:
    assert len(LANGUAGES) == 41
    assert detect_language_from_path("src/app.tsx")[1] == "TypeScript"
    assert detect_language_from_path("Dockerfile.prod")[1] == "Dockerfile"
    assert detect_language_from_path("kernel/entry.S")[1] == "Assembly"
    assert detect_language_from_path("rtl/uart.sv")[1] == "SystemVerilog"
    assert detect_language_from_path("gpu/kernel.cu")[1] == "Cuda"
    assert detect_language_from_path("Makefile")[1] == "Makefile"


def test_pinned_raw_url_validates_inputs() -> None:
    url = build_pinned_raw_url("abx15/Html-CSS-Project", "533b836", "second/index.css")
    assert url == "https://raw.githubusercontent.com/abx15/Html-CSS-Project/533b836/second/index.css"

    for bad_args in (
        ("not-a-repo", "533b836", "a.py"),
        ("owner/repo", "nothex!", "a.py"),
        ("owner/repo", "533b836", "../etc/passwd"),
    ):
        with pytest.raises(ValueError):
            build_pinned_raw_url(*bad_args)


def test_streaming_queries_escape_safely() -> None:
    q = build_streaming_queries("Rust", limit=25, repo_filter="tokio")
    assert "language = 'Rust'" in q["duckdb_sql"]
    assert "LIMIT 25;" in q["duckdb_sql"]
    assert "streaming=True" in q["python_streaming"]


def test_nemotron_skill_loads_and_routes(orchestrator) -> None:
    skill = orchestrator.skills.get("nemotron-code-v3")
    assert skill is not None
    assert skill.category == "Coding"
    selected = orchestrator.skills.select("How do I query nemotron-code-v3 parquet metadata with duckdb?")
    assert any(s.name == "nemotron-code-v3" for s in selected)
    assert orchestrator.skills.select("Hello") == []


async def test_nemotron_tool_is_guest_safe(orchestrator) -> None:
    reset = set_access(Access(owner=False, guest_id="c" * 32))
    try:
        names = {t["name"] for t in orchestrator.tools.available_tools()}
        assert "nemotron_code_meta" in names

        ov, _ = await orchestrator.tools.invoke("nemotron_code_meta", op="overview")
        assert ov.success and "146.3M" in ov.text and "metadata ONLY" in ov.text

        det, _ = await orchestrator.tools.invoke("nemotron_code_meta", op="detect", rel_path="rtl/core.v")
        assert det.success and "Verilog" in det.text and "verilator" in det.text

        qry, _ = await orchestrator.tools.invoke("nemotron_code_meta", op="query", language="Python", limit=10)
        assert qry.success and "DuckDB SQL" in qry.text

        raw, _ = await orchestrator.tools.invoke(
            "nemotron_code_meta",
            op="raw_url",
            repo="owner/repo",
            commit_id="533b836",
            rel_path="src/main.py",
        )
        assert raw.success and raw.text.endswith("/533b836/src/main.py")
    finally:
        reset_access(reset)
