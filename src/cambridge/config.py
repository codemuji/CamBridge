"""Validated runtime configuration: which address, port and certificate files.

Milestone 1 needs exactly one thing from config: a chosen private IPv4
address, a TCP port and paths to the server certificate/key. The rule that
matters: never silently pick a public interface — the phone must reach the
laptop over the trusted LAN only.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PORT = 8443


@dataclass(frozen=True)
class ServeConfig:
    host: str
    port: int = DEFAULT_PORT
    certfile: str | None = None
    keyfile: str | None = None
    web_root: Path | None = None


def private_ipv4_addresses() -> list[str]:
    """All RFC1918/ULA-ish local IPv4 addresses on this machine.

    Uses getaddrinfo on the hostname — stdlib only, no psutil dependency.
    Loopback and link-local are excluded; anything ambiguous is left for the
    user to confirm with --host rather than guessed.
    """
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return []
    seen: list[str] = []
    for *_, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0])
        if ip.is_loopback or ip.is_link_local or ip.is_multicast:
            continue
        if ip.is_private and str(ip) not in seen:
            seen.append(str(ip))
    return seen


def default_host() -> str | None:
    """First private IPv4, or None when the machine has none (e.g. VPN only)."""
    addrs = private_ipv4_addresses()
    return addrs[0] if addrs else None
