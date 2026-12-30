"""Docker implementation: container, volume, network and relay lifecycle.

Isolation, in one place (see docs/SECURITY.md for the reasoning):
  * non-root user, all capabilities dropped, no-new-privileges, default seccomp
    and AppArmor profiles, read-only root filesystem
  * no bind mounts at all: /challenge is a private volume, the rest is tmpfs
  * CPU, memory, PID, file-size and disk limits
  * network "none"; with targets, an internal network that holds only the relays
"""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import logging
import shlex
import tarfile
import time
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import aiodocker
from aiodocker.exceptions import DockerError

from ..config import MB, Settings
from .base import EgressTarget, ExecResult, OnOutput, SandboxError
from .targets import Network

log = logging.getLogger("forge.sandbox")
LABEL = "ctfforge.session"
INSTANCE = "ctfforge.instance"
KILL_GRACE = 8  # seconds past the in-container timeout before we step in


class Shell:
    """An interactive PTY inside a sandbox."""

    def __init__(self, execution: Any, stream: Any) -> None:
        self._exec, self._stream = execution, stream

    async def read(self) -> bytes | None:
        message = await self._stream.read_out()
        return None if message is None else message.data

    async def write(self, data: bytes) -> None:
        await self._stream.write_in(data)

    async def resize(self, cols: int, rows: int) -> None:
        await self._exec.resize(h=max(2, min(rows, 500)), w=max(2, min(cols, 1000)))

    async def close(self) -> None:
        await self._stream.close()


class DockerDriver:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._docker: aiodocker.Docker | None = None
        # Two installs can share one Docker host: each cleans up only its own sandboxes.
        self.instance = hashlib.sha256(settings.secret().encode()).hexdigest()[:16]

    @property
    def docker(self) -> aiodocker.Docker:
        if self._docker is None:
            try:
                self._docker = aiodocker.Docker()
            except (ValueError, OSError) as exc:
                raise SandboxError("Docker is not reachable, so sandboxes cannot start.") from exc
        return self._docker

    async def close(self) -> None:
        if self._docker is not None:
            await self._docker.close()

    async def health(self) -> dict[str, Any]:
        try:
            version = await self.docker.version()
            images = {}
            for name in (self.settings.sandbox_image, self.settings.egress_image):
                try:
                    await self.docker.images.inspect(name)
                    images[name] = True
                except DockerError:
                    images[name] = False
            return {"ok": all(images.values()), "docker": version.get("Version"), "images": images}
        except Exception as exc:  # health must report, never raise
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}

    # --- lifecycle -----------------------------------------------------------
    @staticmethod
    def names(sid: str) -> tuple[str, str, str]:
        return f"ctfforge-s-{sid}", f"ctfforge-v-{sid}", f"ctfforge-n-{sid}"

    def container_config(self, sid: str) -> dict[str, Any]:
        s = self.settings
        _, volume, _ = self.names(sid)
        tmpfs = f"rw,nosuid,nodev,size={s.sandbox_tmp_mb}m,mode=1777"
        host: dict[str, Any] = {
            "NetworkMode": "none",
            "ReadonlyRootfs": True,
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges:true"],
            "Privileged": False,
            "NanoCpus": int(s.sandbox_cpus * 1e9),
            "Memory": s.sandbox_memory_mb * MB,
            "MemorySwap": s.sandbox_memory_mb * MB,  # equal to Memory = no swap
            "PidsLimit": s.sandbox_pids,
            "Ulimits": [
                {"Name": "nofile", "Soft": 4096, "Hard": 4096},
                {"Name": "core", "Soft": 0, "Hard": 0},
                {"Name": "fsize", "Soft": s.sandbox_disk_mb * MB, "Hard": s.sandbox_disk_mb * MB},
            ],
            "Tmpfs": {"/tmp": tmpfs, "/home/ctf": f"{tmpfs.removesuffix(',mode=1777')},uid=1000,gid=1000,mode=0700",
                      "/run": "rw,nosuid,nodev,noexec,size=16m"},
            "Mounts": [{"Type": "volume", "Source": volume, "Target": "/challenge",
                        "VolumeOptions": {"Labels": {LABEL: sid, INSTANCE: self.instance}}}],
            "Init": True,
            "IpcMode": "private",
            "LogConfig": {"Type": "none", "Config": {}},
        }
        if s.sandbox_runtime:
            host["Runtime"] = s.sandbox_runtime
        return {
            "Image": s.sandbox_image, "User": "1000:1000", "WorkingDir": "/challenge", "Hostname": "forge",
            "Cmd": ["sleep", "infinity"], "Env": ["HOME=/home/ctf", "TERM=xterm-256color"],
            "Labels": {LABEL: sid, INSTANCE: self.instance}, "HostConfig": host,
        }

    async def is_running(self, sid: str) -> bool:
        try:
            info = await (await self.docker.containers.get(self.names(sid)[0])).show()
        except DockerError as exc:
            if exc.status == 404:
                return False
            raise
        return bool(info["State"]["Running"])

    async def start(self, sid: str) -> bool:
        """Make sure the container runs. Returns True when /challenge is new and empty."""
        name, volume, _ = self.names(sid)
        fresh = not await self._volume_exists(volume)
        try:
            container = await self.docker.containers.create_or_replace(name, self.container_config(sid))
            await container.start()
        except DockerError as exc:
            log.error("sandbox start failed: %s", exc)
            if exc.status == 404:
                raise SandboxError(
                    f"The image {self.settings.sandbox_image} is missing. Build it with: docker compose build sandbox"
                ) from exc
            raise SandboxError("The sandbox could not be started. The backend log has the reason.") from exc
        return fresh

    async def _volume_exists(self, name: str) -> bool:
        try:
            await (await self.docker.volumes.get(name)).show()
        except DockerError:
            return False
        return True

    async def destroy(self, sid: str, purge: bool) -> None:
        """Remove the container and its network; with purge also the files."""
        name, volume, _ = self.names(sid)
        await self._remove_container(name)
        await self._remove_network(sid)
        if purge and await self._volume_exists(volume):
            try:
                await (await self.docker.volumes.get(volume)).delete()
            except DockerError as exc:
                log.warning("volume %s not removed: %s", volume, exc)

    async def _remove_container(self, name: str) -> None:
        try:
            await (await self.docker.containers.get(name)).delete(force=True, v=True)
        except DockerError as exc:
            if exc.status not in (404, 409):
                raise

    async def list_sessions(self) -> set[str]:
        """Session ids of this install that own a container or a volume."""
        flt = {"label": [f"{INSTANCE}={self.instance}"]}
        containers = await self.docker.containers.list(all=True, filters=flt)
        volumes = (await self.docker.volumes.list(filters=flt)).get("Volumes") or []
        found = {c._container["Labels"][LABEL] for c in containers}
        return found | {v["Labels"][LABEL] for v in volumes if v.get("Labels")}

    # --- network -------------------------------------------------------------
    async def docker_subnets(self) -> list[Network]:
        nets: list[Network] = []
        for net in await self.docker.networks.list():
            for conf in (net.get("IPAM") or {}).get("Config") or []:
                if conf.get("Subnet"):
                    nets.append(ipaddress.ip_network(conf["Subnet"], strict=False))
        return nets

    async def set_targets(self, sid: str, targets: list[EgressTarget]) -> None:
        """Rebuild the session's egress path so that it holds exactly `targets`."""
        name, _, network = self.names(sid)
        container = await self.docker.containers.get(name)
        attached = (await container.show())["NetworkSettings"]["Networks"]
        if network in attached:
            await self._detach(network, name)
        await self._remove_network(sid)
        if not targets:
            return
        net = await self.docker.networks.create({
            "Name": network, "Driver": "bridge", "Internal": True, "Labels": {LABEL: sid},
            # No address on the host side: the sandbox cannot reach host services.
            "Options": {"com.docker.network.bridge.inhibit_ipv4": "true"},
        })
        by_host: dict[tuple[str, str], list[int]] = defaultdict(list)
        for t in targets:
            by_host[(t.alias, t.ip)].append(t.port)
        for i, ((alias, ip), ports) in enumerate(by_host.items()):
            relay = await self.docker.containers.create_or_replace(f"ctfforge-r-{sid}-{i}", {
                "Image": self.settings.egress_image, "Cmd": [ip, *map(str, sorted(set(ports)))],
                "Labels": {LABEL: sid, "ctfforge.role": "relay"},
                "HostConfig": {"NetworkMode": "bridge", "ReadonlyRootfs": True, "CapDrop": ["ALL"],
                               "SecurityOpt": ["no-new-privileges:true"], "Memory": 64 * MB, "PidsLimit": 32,
                               "Sysctls": {"net.ipv4.ip_unprivileged_port_start": "0"},
                               "RestartPolicy": {"Name": "on-failure", "MaximumRetryCount": 3}},
            })
            await net.connect({"Container": relay.id, "EndpointConfig": {"Aliases": [alias]}})
            await relay.start()
        if "none" in attached:
            await self._detach("none", name)
        await net.connect({"Container": name})

    async def _detach(self, network: str, container: str) -> None:
        net = await self.docker.networks.get(network)
        await net.disconnect({"Container": container, "Force": True})

    async def _remove_network(self, sid: str) -> None:
        relays = await self.docker.containers.list(
            all=True, filters={"label": [f"{LABEL}={sid}", "ctfforge.role=relay"]})
        for relay in relays:
            await self._remove_container(relay.id)
        try:
            net = await self.docker.networks.get(self.names(sid)[2])
            await net.delete()
        except DockerError as exc:
            if exc.status != 404:
                raise

    # --- running things --------------------------------------------------------
    async def exec(self, sid: str, command: str, timeout: int, cap: int, on_output: OnOutput | None = None,
                   stdin: bytes | None = None, argv: list[str] | None = None) -> ExecResult:
        """Run one command to the end, the timeout, the output cap, or cancellation."""
        exec_id, started = uuid.uuid4().hex, time.monotonic()
        result, buffer = ExecResult(), bytearray()
        cmd = argv or ["/opt/forge/bin/forge-run", exec_id, str(timeout), command]
        try:
            container = await self.docker.containers.get(self.names(sid)[0])
            execution = await container.exec(cmd, stdin=stdin is not None, stdout=True, stderr=True,
                                             workdir="/challenge")
            async with asyncio.timeout(timeout + KILL_GRACE):
                async with execution.start() as stream:
                    if stdin is not None:
                        for i in range(0, len(stdin), 65536):
                            await stream.write_in(stdin[i:i + 65536])
                    while (message := await stream.read_out()) is not None:
                        chunk = message.data[:cap - len(buffer)]
                        buffer += chunk
                        if chunk and on_output:
                            await on_output(chunk)
                        if len(buffer) >= cap:
                            result.truncated = True
                            break
            if result.truncated:  # after the stream is closed: a full pipe would block the kill
                await self._kill(sid, exec_id)
            result.exit_code = (await execution.inspect()).get("ExitCode")
        except TimeoutError:
            result.timed_out = True
            await self._kill(sid, exec_id)
        except asyncio.CancelledError:
            await asyncio.shield(self._kill(sid, exec_id))
            raise
        except DockerError as exc:
            raise SandboxError(f"The sandbox refused the command: {exc.message}") from exc
        result.output = bytes(buffer)
        result.duration_ms = int((time.monotonic() - started) * 1000)
        # `timeout` exits 124, or 137 after it had to use KILL.
        if result.exit_code == 124 or (result.exit_code == 137 and result.duration_ms >= timeout * 1000):
            result.timed_out = True
        return result

    async def _kill(self, sid: str, exec_id: str) -> None:
        try:
            container = await self.docker.containers.get(self.names(sid)[0])
            execution = await container.exec(["/opt/forge/bin/forge-kill", exec_id])
            async with asyncio.timeout(10), execution.start() as stream:
                while await stream.read_out() is not None:
                    pass
        except (DockerError, TimeoutError) as exc:
            log.warning("could not kill exec %s: %s", exec_id, exc)

    async def shell(self, sid: str, cols: int, rows: int) -> Shell:
        container = await self.docker.containers.get(self.names(sid)[0])
        execution = await container.exec(["/bin/bash", "-i"], stdin=True, stdout=True, stderr=True, tty=True,
                                         environment={"FORGE_INTERACTIVE": "1"}, workdir="/challenge")
        stream = execution.start()
        await stream._init()  # open now, so that resize has a running exec to act on
        shell = Shell(execution, stream)
        await shell.resize(cols, rows)
        return shell

    async def put_file(self, sid: str, source: Path, name: str) -> None:
        """Stream a file from the backend's store into /challenge without loading it."""
        size = source.stat().st_size
        header = tarfile.TarInfo(name)
        header.size, header.mode, header.uid, header.gid = size, 0o644, 1000, 1000
        header.mtime = int(time.time())

        async def body() -> AsyncIterator[bytes]:
            yield header.tobuf(tarfile.PAX_FORMAT)
            with source.open("rb") as fh:
                while chunk := await asyncio.to_thread(fh.read, MB):
                    yield chunk
            yield b"\0" * (-size % tarfile.BLOCKSIZE + 2 * tarfile.BLOCKSIZE)

        container = self.names(sid)[0]
        async with self.docker._query(f"containers/{container}/archive", method="PUT", data=body(),
                                      params={"path": "/challenge"},
                                      headers={"Content-Type": "application/x-tar"}, timeout=None):
            pass

    async def usage_mb(self, sid: str) -> int:
        result = await self.exec(sid, "du -sm /challenge 2>/dev/null | cut -f1", 20, 4096)
        return int(result.text.strip() or 0) if result.text.strip().isdigit() else 0


def quote(path: str) -> str:
    return shlex.quote(path)


__all__ = ["DockerDriver", "Shell", "quote"]
