"""Tests for the Web CTF agent: scope gate, http_probe tool, flag verification, owner gating."""

from __future__ import annotations

import httpx
import pytest

from pcp.agents.code_agent import _claims_unseen_flag
from pcp.core.ctf_scope import (
    build_scope,
    current_scope,
    host_in_scope,
    normalize_host,
    reset_scope,
    set_scope,
)
from pcp.tools.web_ctf_tools import HttpProbeTool


def test_normalize_host_strips_scheme_and_port() -> None:
    assert normalize_host("http://127.0.0.1:8000/a/b") == "127.0.0.1"
    assert normalize_host("https://Lab.Example.com") == "lab.example.com"
    assert normalize_host("localhost:3000") == "localhost"
    assert normalize_host("") == ""


def test_build_scope_collects_hosts_and_defaults() -> None:
    scope = build_scope("http://127.0.0.1:8000", extra_hosts=["lab.local", "http://127.0.0.1:8000"])
    assert scope.hosts == ("127.0.0.1", "lab.local")  # de-duplicated, port dropped
    assert scope.is_active()
    assert scope.max_turns == 24
    # An invalid regex falls back to the safe default rather than raising later.
    bad = build_scope("http://x", flag_format="(unclosed[")
    bad.flag_pattern()  # must not raise


def test_host_in_scope_blocks_everything_without_a_scope() -> None:
    ok, reason = host_in_scope("http://127.0.0.1:8000/", build_scope(""))
    assert ok is False
    assert "No authorized target" in reason


def test_host_in_scope_exact_match_only() -> None:
    scope = build_scope("http://127.0.0.1:8000")
    assert host_in_scope("http://127.0.0.1:8000/admin", scope)[0] is True
    assert host_in_scope("http://127.0.0.1:9999/admin", scope)[0] is True  # port ignored for match
    # A neighbouring / third-party host is refused.
    assert host_in_scope("http://evil.com/", scope)[0] is False
    assert host_in_scope("http://sub.127.0.0.1/", scope)[0] is False
    # Non-HTTP schemes are refused.
    assert host_in_scope("file:///etc/passwd", scope)[0] is False


@pytest.mark.asyncio
async def test_http_probe_refuses_without_scope() -> None:
    tool = HttpProbeTool()
    res = await tool.execute(url="http://127.0.0.1:8000/")
    assert res.success is False
    assert "No authorized target" in res.error


@pytest.mark.asyncio
async def test_http_probe_refuses_out_of_scope_host() -> None:
    token = set_scope(build_scope("http://127.0.0.1:8000"))
    try:
        res = await HttpProbeTool().execute(url="http://example.org/")
        assert res.success is False
        assert "Out of scope" in res.error
    finally:
        reset_scope(token)


@pytest.mark.asyncio
async def test_http_probe_returns_raw_response_and_records_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"X-Secret": "flag{headers_matter}", "Content-Type": "text/plain"},
            text="nothing to see",
            request=request,
        )

    transport = httpx.MockTransport(handler)
    real_client = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs.pop("verify", None)
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", fake_client)

    scope = build_scope("http://127.0.0.1:8000", flag_format=r"flag\{[^}]+\}")
    token = set_scope(scope)
    try:
        res = await HttpProbeTool().execute(url="http://127.0.0.1:8000/", method="GET")
        assert res.success is True
        assert "HTTP 200" in res.text
        assert "secret: flag{headers_matter}" in res.text.lower()  # raw headers are shown
        assert "flag{headers_matter}" in current_scope().found_flags  # harness saw it
    finally:
        reset_scope(token)


def test_flag_verification_rejects_unseen_claim() -> None:
    scope = build_scope("http://x", flag_format=r"flag\{[^}]+\}")
    # A flag the harness never saw in raw output must be flagged as unverified.
    assert _claims_unseen_flag("The flag is flag{made_up}", scope) is True
    # Once the harness has recorded it, the same claim is accepted.
    scope.found_flags.append("flag{made_up}")
    assert _claims_unseen_flag("The flag is flag{made_up}", scope) is False
    # An answer with no flag-shaped string is not treated as a claim.
    assert _claims_unseen_flag("I could not recover the flag.", scope) is False


def test_http_probe_is_owner_only() -> None:
    from pcp.core.access import GUEST_TOOL_CATEGORIES

    assert HttpProbeTool().category == "webctf"
    assert "webctf" not in GUEST_TOOL_CATEGORIES
