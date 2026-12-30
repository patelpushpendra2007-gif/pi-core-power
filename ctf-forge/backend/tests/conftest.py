from __future__ import annotations

import socket
import subprocess
import threading
import time

import pytest
import uvicorn


@pytest.fixture(scope="session")
def llm_url():
    from tests.fake_llm import app

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


@pytest.fixture
def client(tmp_path, monkeypatch, llm_url):
    """The whole app on a temporary database, talking to the scripted model."""
    from fastapi.testclient import TestClient

    from app.api import auth
    from app.config import get_settings
    from app.main import app

    monkeypatch.setenv("FORGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FORGE_EMBEDDER", "hashing")
    monkeypatch.setenv("OLLAMA_URL", llm_url)
    monkeypatch.setenv("FORGE_CHUNK_BYTES", "1000")
    get_settings.cache_clear()
    auth._attempts._hits.clear()
    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()


@pytest.fixture
def user(client):
    r = client.post("/api/auth/register", json={"email": "a@example.com", "password": "correct horse"})
    assert r.status_code == 201, r.text
    client.post("/api/me/disclaimer")
    return client


def docker_ready() -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", "ctf-forge/sandbox:latest", "ctf-forge/egress:latest"],
                              capture_output=True).returncode == 0
    except OSError:
        return False
