"""The HTTP and WebSocket API, end to end, against a real sandbox and a scripted model."""
from __future__ import annotations

import base64
import hashlib
import time

import pytest
from starlette.websockets import WebSocketDisconnect

from tests.conftest import docker_ready

needs_docker = pytest.mark.skipif(not docker_ready(), reason="needs the sandbox images")
FLAG = "flag{b4se64_is_n0t_encryption}"


def upload(client, sid, name, data):
    up = client.post(f"/api/sessions/{sid}/uploads", json={"name": name, "size": len(data)}).json()
    for i in reversed(range(up["chunks"])):  # any order works
        part = data[i * up["chunk_bytes"]:(i + 1) * up["chunk_bytes"]]
        assert client.put(f"/api/sessions/{sid}/uploads/{up['id']}/{i}", content=part).status_code == 204
    r = client.post(f"/api/sessions/{sid}/uploads/{up['id']}/complete")
    assert r.status_code == 201, r.text
    return r.json()


def wait(client, sid, ready, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        detail = client.get(f"/api/sessions/{sid}").json()
        if ready(detail):
            return detail
        time.sleep(0.2)
    raise AssertionError(f"timed out; last state: {str(detail)[:3000]}")


def new(client, title="Baby base", category="crypto"):
    r = client.post("/api/sessions", json={"title": title, "category": category})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# --- accounts ------------------------------------------------------------------
def test_account_flow(client):
    assert client.get("/api/me").status_code == 401
    body = {"email": "A@Example.com", "password": "correct horse"}
    r = client.post("/api/auth/register", json=body)
    cookie = r.headers["set-cookie"]
    assert r.status_code == 201 and "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert "password" not in r.text
    assert client.post("/api/auth/register", json=body).status_code == 409
    assert client.post("/api/sessions", json={"title": "x"}).status_code == 403  # disclaimer first
    client.post("/api/me/disclaimer")
    assert client.post("/api/sessions", json={"title": "x"}).status_code == 201
    client.post("/api/auth/logout")
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/auth/login", json={**body, "password": "wrong wrong wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={**body, "email": "a@example.com"}).status_code == 200


def test_login_is_rate_limited(client):
    body = {"email": "x@example.com", "password": "wrong password"}
    codes = [client.post("/api/auth/login", json=body).status_code for _ in range(12)]
    assert codes[0] == 401 and codes[-1] == 429


def test_users_cannot_see_each_other(user):
    sid = new(user)
    user.cookies.clear()
    user.post("/api/auth/register", json={"email": "b@example.com", "password": "another horse"})
    for method, path in [("get", ""), ("delete", ""), ("get", "/writeup"), ("get", "/commands"), ("post", "/reset"),
                         ("post", "/stop")]:
        assert getattr(user, method)(f"/api/sessions/{sid}{path}").status_code == 404, path
    for path in ("", "/terminal"):
        with pytest.raises(WebSocketDisconnect), user.websocket_connect(f"/ws/sessions/{sid}{path}"):
            pass


def test_cross_site_requests_are_refused(user):
    evil = {"origin": "https://evil.example"}
    assert user.post("/api/sessions", json={"title": "x"}, headers=evil).status_code == 403
    sid = new(user)
    with pytest.raises(WebSocketDisconnect), user.websocket_connect(f"/ws/sessions/{sid}/terminal", headers=evil):
        pass
    assert user.post("/api/sessions", json={"title": "x"}, headers={"origin": "http://localhost:3000"}).status_code == 201


def test_settings_are_validated(user):
    good = {"flag_formats": ["THM{...}"], "max_steps": 40, "default_targets": ["nc 10.10.10.10 1337"]}
    saved = user.put("/api/me/settings", json=good).json()["settings"]
    assert saved["max_steps"] == 40 and saved["default_targets"] == ["10.10.10.10:1337"]
    for bad in ({"flag_formats": ["nope"]}, {"flag_formats": ["re:("]}, {"max_steps": 0}, {"default_targets": ["10.0.0.0/8:1"]},
                {"model_profile": "unknown"}):
        assert user.put("/api/me/settings", json=bad).status_code == 422, bad
    assert [p["id"] for p in user.get("/api/models").json()["profiles"]] == ["ollama", "ctf-forge", "vllm", "api"]


def test_upload_validation(user):
    sid = new(user)
    assert user.post(f"/api/sessions/{sid}/uploads", json={"name": "a", "size": 501 * 1024 * 1024}).status_code == 413
    up = user.post(f"/api/sessions/{sid}/uploads", json={"name": "a", "size": 1500}).json()
    base = f"/api/sessions/{sid}/uploads/{up['id']}"
    assert user.put(f"{base}/0", content=b"x" * 999).status_code == 422
    assert user.put(f"{base}/1", content=b"x" * 501).status_code == 422
    assert user.put(f"{base}/2", content=b"").status_code == 422
    assert user.post(f"{base}/complete").status_code == 409
    user.put(f"{base}/0", content=b"x" * 1000)
    assert user.get(base).json()["received"] == [0]
    assert user.get(f"/api/sessions/{sid}/uploads/../../x").status_code == 404


def test_targets_need_authorisation(user):
    sid = new(user)
    path = f"/api/sessions/{sid}/targets"
    assert user.post(path, json={"address": "10.9.9.9:80", "authorized": False}).status_code == 422


# --- the real thing --------------------------------------------------------------
@needs_docker
@pytest.mark.docker
def test_solve_from_upload_to_writeup(user):
    sid = new(user)
    try:
        layered = base64.b64encode(base64.b32encode(FLAG.encode()))
        with user.websocket_connect(f"/ws/sessions/{sid}") as ws:
            assert ws.receive_json() == {"type": "ready"}
            file = upload(user, sid, "../note.txt", layered)
            assert file["name"] == "note.txt" and file["sha256"] == hashlib.sha256(layered).hexdigest()
            assert user.post(f"/api/sessions/{sid}/messages", json={"content": "Solve it"}).status_code == 202
            kinds, output = [], ""
            while True:
                event = ws.receive_json()
                kinds.append(event["type"])
                output += event.get("data", "") if event["type"] == "output" else ""
                if event["type"] in ("writeup", "error"):
                    break
        assert {"file", "token", "step", "output", "flag", "session", "writeup"} <= set(kinds) and FLAG in output
        detail = wait(user, sid, lambda d: d["session"]["status"] == "solved")
        assert detail["session"]["flag"] == FLAG
        assert [s["tool"] for s in detail["steps"]] == ["run_command", "run_command", "submit_flag"]
        assert detail["steps"][1]["hypothesis"] and detail["steps"][1]["ok"]
        assert [(f["value"], f["accepted"]) for f in detail["flags"]] == [(FLAG, True)]
        triage = detail["files"][0]["triage"]
        assert triage["type"].startswith("ASCII text") and triage["entropy"] > 3

        text = user.get(f"/api/sessions/{sid}/writeup").text
        assert FLAG in text and "not encrypted" in text and "decode auto" in text
        assert user.get(f"/api/sessions/{sid}/writeup?format=pdf").content.startswith(b"%PDF")
        log = user.get(f"/api/sessions/{sid}/commands").json()
        assert {c["source"] for c in log} == {"agent", "system"} and any("decode auto" in c["command"] for c in log)
        stats = user.get("/api/stats").json()
        assert stats["solved"] == 1 and stats["avg_steps"] == 3.0
        fid = file["id"]
        assert "00000000  " in user.get(f"/api/sessions/{sid}/files/{fid}/preview").json()["hex"]
        assert user.get(f"/api/sessions/{sid}/files/{fid}/image").status_code == 415
        assert user.get(f"/api/sessions/{sid}/files/{fid}/download").content == layered
    finally:
        assert user.delete(f"/api/sessions/{sid}").status_code == 204
    assert user.get(f"/api/sessions/{sid}").status_code == 404


@needs_docker
@pytest.mark.docker
def test_stop_resume_chat_and_terminal(user):
    sid = new(user, "Slow one", "misc")
    try:
        user.post(f"/api/sessions/{sid}/messages", json={"content": "slow please"})
        wait(user, sid, lambda d: d["steps"])
        assert user.post(f"/api/sessions/{sid}/messages", json={"content": "again"}).status_code == 409
        time.sleep(1.5)
        started = time.time()
        assert user.post(f"/api/sessions/{sid}/stop").status_code == 204
        assert time.time() - started < 10
        detail = user.get(f"/api/sessions/{sid}").json()
        assert detail["session"]["status"] == "stopped" and detail["can_resume"]
        assert user.post(f"/api/sessions/{sid}/resume").status_code == 202
        wait(user, sid, lambda d: d["session"]["status"] == "idle")

        user.post(f"/api/sessions/{sid}/messages", json={"content": "What is base64?", "mode": "chat"})
        detail = wait(user, sid, lambda d: d["session"]["status"] == "idle" and "**Base64**" in d["messages"][-1]["content"])

        with user.websocket_connect(f"/ws/sessions/{sid}/terminal?cols=90&rows=20") as ws:
            ws.send_bytes(b"stty size; echo do''ne\n")
            seen = b""
            while b"done" not in seen or b"20 90" not in seen:
                seen += ws.receive_bytes()
            ws.send_text('{"cols": 100, "rows": 30}')
            ws.send_bytes(b"stty size; id -un\n")
            while b"30 100" not in seen:
                seen += ws.receive_bytes()
        assert b"777;forge" not in seen
        log = user.get(f"/api/sessions/{sid}/commands").json()
        assert any(c["source"] == "user" and c["command"].startswith("stty size") for c in log)
        assert user.post(f"/api/sessions/{sid}/reset").status_code == 204
        assert user.get(f"/api/sessions/{sid}").json()["sandbox_running"] is False
    finally:
        assert user.delete(f"/api/sessions/{sid}").status_code == 204


@needs_docker
@pytest.mark.docker
def test_own_docker_network_is_not_a_target(user):
    sid = new(user)
    r = user.post(f"/api/sessions/{sid}/targets", json={"address": "172.17.0.1:22", "authorized": True})
    assert r.status_code == 422 and "Docker network" in r.json()["detail"]
