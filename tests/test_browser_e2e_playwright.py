"""Real headless Chromium end-to-end tests for PCP 6.1 browser tools and scheduler run-due."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pcp.api.server import create_app
from pcp.core.orchestrator import PCPOrchestrator
from pcp.tools.browser_tools import (
    BrowserAuditTool,
    BrowserCloseTool,
    BrowserInteractTool,
    BrowserOpenTool,
    BrowserScreenshotTool,
    BrowserSessionManager,
)

playwright_pkg = pytest.importorskip("playwright")

_HTML = """<!DOCTYPE html>
<html>
<head><title>PCP Browser E2E Test</title></head>
<body>
  <h1>Browser Lab</h1>
  <img src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==" />
  <input id="name-input" type="text" placeholder="Your name" />
  <button id="submit-btn" type="button">Greet</button>
  <p id="greeting">Waiting</p>
  <script>
    console.error("E2E intentional console error");
    fetch("/missing-endpoint");
    document.getElementById("submit-btn").addEventListener("click", () => {
      const val = document.getElementById("name-input").value || "World";
      document.getElementById("greeting").textContent = "Hello, " + val;
    });
  </script>
</body>
</html>
"""


class _TestHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/missing-endpoint":
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"not found")
            return
        body = _HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args) -> None:
        return


async def test_real_chromium_open_interact_audit_screenshot_close(isolated_config) -> None:
    server = HTTPServer(("127.0.0.1", 0), _TestHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}/"

    # With allow_local_dev=False (default), localhost must be blocked
    strict_mgr = BrowserSessionManager(isolated_config)
    blocked = await BrowserOpenTool(strict_mgr).execute(url=url)
    assert blocked.success is False
    assert "blocked" in blocked.error.lower() or "local" in blocked.error.lower()

    # With allow_local_dev=True, full live Chromium lifecycle must pass
    isolated_config.settings.browser.allow_local_dev = True
    manager = BrowserSessionManager(isolated_config)
    try:
        opened = await BrowserOpenTool(manager).execute(url=url, wait_until="networkidle")
        assert opened.success, opened.error
        assert "Title: PCP Browser E2E Test" in opened.text
        assert "HTTP Status: 200" in opened.text
        assert "E2E intentional console error" in opened.text
        assert "404" in opened.text
        assert "#submit-btn" in opened.text

        filled = await BrowserInteractTool(manager).execute(
            action="fill",
            selector="#name-input",
            value="PCP",
        )
        assert filled.success, filled.error

        clicked = await BrowserInteractTool(manager).execute(
            action="click",
            selector="#submit-btn",
        )
        assert clicked.success, clicked.error
        assert "Hello, PCP" in clicked.text

        audited = await BrowserAuditTool(manager).execute()
        assert audited.success, audited.error
        assert audited.data["score"] < 100
        assert any("alt text" in i for i in audited.data["issues"])
        assert len(audited.data["console_errors"]) >= 1
        assert any(r["status"] == 404 for r in audited.data["network_errors"])

        shot = await BrowserScreenshotTool(manager).execute(full_page=False)
        assert shot.success, shot.error
        shot_path = Path(shot.artifacts[0])
        assert shot_path.exists() and shot_path.read_bytes().startswith(b"\x89PNG")
    finally:
        closed = await BrowserCloseTool(manager).execute()
        assert closed.success
        assert not manager.has_active_page
        server.shutdown()
        server.server_close()


def test_run_due_schedules_endpoint_executes_and_records_outcome(isolated_config, monkeypatch) -> None:
    token = "test-scheduler-token-1234567890"
    monkeypatch.setenv("PCP_ACCESS_TOKEN", token)
    orch = PCPOrchestrator(config=isolated_config)
    app = create_app(orch)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    headers = {"Authorization": f"Bearer {token}"}

    created = client.post(
        "/api/schedules",
        headers=headers,
        json={
            "title": "Past math task",
            "prompt": "Solve 2+2",
            "schedule_type": "one_off",
            "fire_time": "2025-01-01T00:00:00Z",
        },
    )
    assert created.status_code == 200
    job_id = created.json()["task"]["id"]

    # Guests cannot trigger run-due
    assert client.post("/api/schedules/run-due").status_code in {401, 403}

    run_res = client.post("/api/schedules/run-due", headers=headers)
    assert run_res.status_code == 200
    body = run_res.json()
    assert body["count"] == 1
    ran = body["executed"][0]
    assert ran["id"] == job_id
    assert ran["state"] == "completed"
    assert ran["last_status"] == "completed"
    assert ran["last_output"]
