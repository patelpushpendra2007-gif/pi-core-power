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


def test_nemotron_3_models_skill(orchestrator) -> None:
    skill = orchestrator.skills.get("nemotron-3-models")
    assert skill is not None
    assert skill.category == "Coding"
    for marker in ("30B", "120B", "550B", "enable_thinking", "OpenMDW-1.1"):
        assert marker in skill.body
    selected = orchestrator.skills.select("Compare nemotron super vl and nemotron ultra nvfp4")
    assert any(s.name == "nemotron-3-models" for s in selected)


async def test_nvidia_nemotron_provider_and_thinking(isolated_config, monkeypatch) -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from pcp.brain.manager import BrainManager

    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    brain = BrainManager(isolated_config)
    assert "nvidia" in brain.providers
    assert not brain.providers["nvidia"].is_configured()

    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test-key")
    assert brain.providers["nvidia"].is_configured()
    nv_cfg = isolated_config.models.providers["nvidia"]
    assert nv_cfg.tiers["best"] == "nvidia/nemotron-3-ultra-550b-a55b"
    assert nv_cfg.tiers["balanced"] == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert nv_cfg.tiers["fast"] == "nvidia/nemotron-3.5-lightning-30b-a3b"

    captured = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="Final answer", reasoning_content="Step 1 thought"))],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
        )

    prov = brain.providers["nvidia"]
    prov._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(side_effect=fake_create))))
    resp = await prov.generate([{"role": "user", "content": "hi"}], extended_thinking=True)
    assert resp.content == "Final answer"
    assert resp.thinking == "Step 1 thought"
    assert captured["top_p"] == 0.95
    assert captured["extra_body"] == {"chat_template_kwargs": {"enable_thinking": True}}

    await prov.generate([{"role": "user", "content": "hi"}], extended_thinking=False)
    assert captured["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}}
