"""Isolation tests against a real Docker daemon and the real sandbox image."""
from __future__ import annotations

import asyncio
import subprocess
import uuid

import pytest
import pytest_asyncio

from app.config import Settings
from app.sandbox.base import EgressTarget, SandboxError
from app.sandbox.docker_driver import DockerDriver
from app.sandbox.manager import AuditRecord, SandboxManager, SessionSpec
from tests.conftest import docker_ready

pytestmark = [pytest.mark.docker, pytest.mark.skipif(not docker_ready(), reason="needs the sandbox images")]


@pytest_asyncio.fixture
async def box(tmp_path):
    """(manager, session id, audit log, spec) with a real sandbox behind it."""
    settings = Settings(data_dir=tmp_path, sandbox_memory_mb=1024, sandbox_disk_mb=50)
    driver, log, spec, sid = DockerDriver(settings), [], SessionSpec("user1"), "t" + uuid.uuid4().hex[:12]

    async def load(_sid):
        return spec

    async def audit(record: AuditRecord):
        log.append(record)

    async def notify(_sid, _event):
        pass

    manager = SandboxManager(settings, driver, load, audit, notify)
    yield manager, sid, log, spec
    await manager.destroy(sid, purge=True)
    await driver.close()


async def sh(box, command, timeout=20):
    result = await box[0].run(box[1], command, timeout, "agent")
    return result.text.strip()


async def test_isolation(box):
    assert await sh(box, "id -u") == "1000"
    assert "CapEff:\t0000000000000000" in await sh(box, "cat /proc/self/status")
    assert "NoNewPrivs:\t1" in await sh(box, "cat /proc/self/status")
    assert "Seccomp:\t2" in await sh(box, "cat /proc/self/status")
    assert "Read-only file system" in await sh(box, "touch /usr/x /etc/x")
    assert "No such file" in await sh(box, "ls /var/run/docker.sock")
    assert await sh(box, "touch /challenge/a /tmp/b ~/c && echo writable") == "writable"
    # Only loopback exists: no interface, no route, no DNS.
    assert await sh(box, "ls /sys/class/net") == "lo"
    assert await sh(box, "timeout 3 curl -s http://1.1.1.1 || echo blocked") == "blocked"
    # Nothing on the host is mounted.
    mounts = await sh(box, "awk '$3!~/proc|sysfs|cgroup|devpts|mqueue|tmpfs|overlay/{print $2}' /proc/mounts")
    assert set(mounts.split()) <= {"/challenge", "/etc/resolv.conf", "/etc/hostname", "/etc/hosts", "/usr/sbin/docker-init",
                                   "/sbin/docker-init"}


async def test_output_streams_and_is_audited(box):
    manager, sid, log, _ = box
    chunks = []

    async def on_output(data):
        chunks.append((asyncio.get_running_loop().time(), data))

    result = await manager.run(sid, "echo one; sleep 1; echo two >&2; exit 3", 10, "agent", on_output)
    assert result.exit_code == 3 and result.output == b"one\ntwo\n"
    assert chunks[-1][0] - chunks[0][0] > 0.8  # live, not all at the end
    assert log[-1].command.startswith("echo one") and log[-1].result.exit_code == 3 and log[-1].user_id == "user1"


async def test_timeout_and_cap_and_stop_kill_the_process(box):
    manager, sid, _, _ = box
    result = await manager.run(sid, "sleep 300 & setsid sleep 301 & sleep 302", 2, "agent")
    assert result.timed_out and result.duration_ms < 9000

    result = await manager.run(sid, "yes", 30, "agent", cap=100_000)
    assert result.truncated and len(result.output) == 100_000 and result.duration_ms < 9000

    task = asyncio.create_task(manager.run(sid, "sleep 303", 60, "agent"))
    await asyncio.sleep(1.5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.3)
    assert await sh(box, "pgrep -fa 'sleep 30[23]|yes' | grep -v pgrep | grep -v forge-run || echo gone") == "gone"


async def test_pid_limit(box):
    out = await sh(box, "for i in $(seq 700); do sleep 5 & done 2>&1 | head -1; echo survived", 30)
    assert "survived" in out


async def test_files_survive_idle_but_not_purge(box, tmp_path):
    manager, sid, _, spec = box
    source = tmp_path / "chal"
    source.write_bytes(b"data" * 1000)
    spec.files.append((source, "chal name.bin"))
    assert await sh(box, "stat -c '%s %U' 'chal name.bin'") == "4000 ctf"
    result = await manager.write_file(sid, "/challenge/work/solve.py", b"print(41+1)\n" * 1)
    assert result.exit_code == 0
    await manager.destroy(sid, purge=False)
    assert await sh(box, "python3 work/solve.py") == "42"
    await manager.destroy(sid, purge=True)
    assert await sh(box, "ls") == "'chal name.bin'" or await sh(box, "ls") == "chal name.bin"


async def test_disk_quota(box):
    manager, sid, _, _ = box
    await sh(box, "head -c 40000000 /dev/zero > a; head -c 40000000 /dev/zero > b")
    await manager.upkeep()
    with pytest.raises(SandboxError, match="quota"):
        await sh(box, "echo hi")
    await sh(box, "rm a b")
    assert await sh(box, "echo hi") == "hi"


async def test_shell_is_a_tty_and_reports_commands(box):
    manager, sid, _, _ = box
    shell = await manager.shell(sid, 100, 30)
    await shell.write(b"tty; stty size\n")
    seen = b""
    async with asyncio.timeout(10):
        while b"30 100" not in seen or b"]777;forge;0;" not in seen:
            seen += await shell.read() or b""
    assert b"/dev/pts/" in seen
    await shell.close()


async def test_cleanup_leaves_other_installs_alone(box, tmp_path):
    manager, sid, _, _ = box
    await sh(box, "true")
    other = DockerDriver(Settings(data_dir=tmp_path / "other"))
    assert sid in await manager.driver.list_sessions() and sid not in await other.list_sessions()
    await other.close()


async def test_idle_reaping(box):
    manager, sid, _, _ = box
    await sh(box, "true")
    manager._last_used[sid] -= 3600 * 5
    manager.hold(sid, 0)
    manager._last_used[sid] -= 3600 * 5
    await manager.upkeep()
    assert not await manager.driver.is_running(sid)


@pytest.fixture
def lab():
    """Two lab servers on Docker's default bridge: one gets allowlisted, one does not."""
    ids = []
    for text in ("allowed", "secret"):
        cid = subprocess.run(
            ["docker", "run", "-d", "--rm", "--entrypoint", "sh", "ctf-forge/sandbox:latest", "-c",
             f"cd /tmp && echo {text} > index.html && python3 -m http.server 8000"],
            capture_output=True, text=True, check=True).stdout.strip()
        ip = subprocess.run(["docker", "inspect", "-f", "{{.NetworkSettings.Networks.bridge.IPAddress}}", cid],
                            capture_output=True, text=True, check=True).stdout.strip()
        ids.append((cid, ip))
    yield [ip for _, ip in ids]
    for cid, _ in ids:
        subprocess.run(["docker", "kill", cid], capture_output=True)


async def test_egress_reaches_only_the_target(box, lab):
    manager, sid, _, spec = box
    allowed, other = lab
    await sh(box, "true")  # started with no network
    target = EgressTarget("chal.example.com", 8000, allowed, "chal.example.com")
    spec.targets = [target]
    await manager.apply_targets(sid, [target])
    await asyncio.sleep(1.5)
    assert await sh(box, "curl -s -m 5 http://chal.example.com:8000/") == "allowed"

    async def blocked(probe):
        assert await sh(box, f"timeout 4 {probe} >/dev/null 2>&1 && echo OPEN || echo blocked", 15) == "blocked", probe

    await blocked("nc -zw2 chal.example.com 22")  # same host, other port
    await blocked(f"nc -zw2 {other} 8000")  # neighbour on the same network
    await blocked(f"nc -zw2 {allowed} 8000")  # the target, round the relay
    await blocked("nc -zw2 1.1.1.1 53")
    await blocked("getent hosts pypi.org")  # no DNS tunnel
    gateway = await sh(box, "ip route 2>/dev/null | awk '/default/{print $3}'; hostname -I")
    net = gateway.split()[0].rsplit(".", 1)[0]
    listener = subprocess.Popen(["python3", "-m", "http.server", "18999", "--bind", "0.0.0.0"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        await blocked(f"nc -zw2 {net}.1 18999")  # the host itself
    finally:
        listener.kill()

    await manager.destroy(sid, purge=False)  # a restarted sandbox keeps its allowlist
    await sh(box, "true")
    await asyncio.sleep(1.5)
    assert await sh(box, "curl -s -m 5 http://chal.example.com:8000/") == "allowed"
    await manager.apply_targets(sid, [])
    assert await sh(box, "curl -s -m 5 http://chal.example.com:8000/ || echo blocked") == "blocked"
