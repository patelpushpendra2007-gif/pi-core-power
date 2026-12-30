"""Validation of the egress allowlist entries."""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Iterable

from .base import EgressTarget, SandboxError

HOSTNAME = re.compile(r"(?=.{1,253}$)[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9])?(\.[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9])?)*")
Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def parse(text: str) -> tuple[str, int]:
    """Accept `host:port`, `nc host port`, or `http(s)://host[:port]/...`."""
    text = text.strip()
    if m := re.fullmatch(r"(https?)://([^/:\s]+)(?::(\d+))?(?:/\S*)?", text, re.I):
        host, port = m[2], int(m[3] or (443 if m[1].lower() == "https" else 80))
    elif m := re.fullmatch(r"(?:nc\s+)?([^\s:/]+)[\s:]+(\d+)", text):
        host, port = m[1], int(m[2])
    else:
        raise SandboxError("Enter one target as host:port. Ranges and wildcards are not allowed.")
    host = host.lower().rstrip(".")
    if not HOSTNAME.fullmatch(host):
        raise SandboxError("That host name is not valid.")
    if not 1 <= port <= 65535:
        raise SandboxError("The port must be between 1 and 65535.")
    return host, port


def refusal(ip: str, denied: Iterable[Network]) -> str | None:
    """Why this address may never be a target, or None when it is fine.

    Private lab ranges (10/8, 192.168/16, VPN labs) are fine. This machine, cloud
    metadata services and CTF-Forge's own containers are not.
    """
    addr = ipaddress.ip_address(ip)
    if addr.version == 6:
        return "Only IPv4 targets are supported."
    if addr.is_loopback or addr.is_unspecified:
        return "That address is the CTF-Forge machine itself."
    if addr.is_link_local or addr.is_multicast or addr == ipaddress.ip_address("255.255.255.255"):
        return "Link-local, metadata and multicast addresses are not allowed."
    if any(addr in net for net in denied):
        return ("That address belongs to a Docker network on this machine. "
                "Set FORGE_ALLOW_DOCKER_TARGETS=true if your lab target is a local container.")
    return None


async def resolve(host: str, port: int, denied: Iterable[Network], alias: str) -> EgressTarget:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            host, port, family=socket.AF_INET, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise SandboxError(f"Could not resolve {host}.") from exc
    ips = sorted({str(info[4][0]) for info in infos})
    denied = list(denied)
    for ip in ips:  # every answer must be acceptable, not only the one we pin
        if reason := refusal(ip, denied):
            raise SandboxError(reason)
    return EgressTarget(host=host, port=port, ip=ips[0], alias=alias)


def is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True
