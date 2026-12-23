"""Read-only diagnostics shared by both desktop backends."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from ipaddress import ip_address
import re
import socket
import ssl
from typing import Any, Mapping


def _handshake(value: Any) -> str:
    if not isinstance(value, str) or value.startswith("0001-"):
        return ""
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            return stamp.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    except (ValueError, OverflowError, OSError):
        pass
    return ""


def _traffic(value: Any) -> str:
    if type(value) is not int or not 0 <= value < 2**63:
        return "Unknown"
    if value < 1024:
        return f"{value} B"
    for unit in ("KiB", "MiB", "GiB", "TiB", "PiB", "EiB"):
        value /= 1024
        if value < 1024:
            return f"{value:.1f} {unit}"
    return "Unknown"


def _protocol(value: Any) -> str:
    if value == "wg-v1-ts-pqh-v1":
        return "Hybrid PQ"
    if value == "wg-v1":
        return "WireGuard"
    return "Unknown" if value else ""


def _route(peer: Mapping[str, Any]) -> str:
    # Relay also names an idle peer's home DERP. Match the CLI's precedence
    # and only describe a route for a recently active peer.
    if peer.get("Active") is False:
        return "Idle"
    if peer.get("Active") is True:
        if peer.get("CurAddr"):
            return "Direct"
        if peer.get("PeerRelay"):
            return "Peer relay"
        if peer.get("Relay"):
            return "DERP"
    return "Unknown"


@dataclass(frozen=True, slots=True)
class PeerStats:
    route: str = "Unknown"
    protocol: str = ""
    last_protocol: str = ""
    handshake: str = ""
    received: str = "Unknown"
    sent: str = "Unknown"

    @classmethod
    def from_status(cls, peer: Mapping[str, Any]) -> PeerStats:
        return cls(_route(peer), _protocol(peer.get("Protocol")), _protocol(peer.get("LastProtocol")),
                   _handshake(peer.get("LastHandshake")), _traffic(peer.get("RxBytes")), _traffic(peer.get("TxBytes")))

    def summary(self, connected: bool) -> str:
        if not connected:
            return "Inactive"
        if self.protocol:
            return f"{self.route} · {self.protocol}"
        if self.last_protocol:
            return f"{self.route} · Last session: {self.last_protocol}"
        return self.route


@dataclass(frozen=True, slots=True)
class PingResult:
    latency: str
    route: str

    @property
    def label(self) -> str:
        return f"{self.latency} · {self.route}"


# Tailscale ping has no JSON mode. Parse only the last successful response,
# even when the first packet used DERP during direct path discovery.
_PONG = re.compile(r"^pong from .* via (\S+) in (\d+(?:\.\d+)?)(ms|s|µs|us|ns)$")


def parse_ping(output: str) -> PingResult:
    for line in reversed(output.splitlines()):
        match = _PONG.fullmatch(line.strip())
        if not match:
            continue
        via, latency, unit = match.groups()
        if via == "TSMP":
            route = "TSMP"
        elif via.startswith("DERP("):
            route = "DERP"
        elif via.startswith("peer-relay("):
            route = "Peer relay"
        else:
            host, _, port = via.rpartition(":")
            try:
                ip_address(host.strip("[]"))
                route = "Direct" if port.isdecimal() else "Unknown route"
            except ValueError:
                route = "Unknown route"
        return PingResult(f"{latency} {unit}", route)
    raise ValueError("No recognizable reply from tailscale ping")


def network_report(report: Mapping[str, Any]) -> str:
    def answer(key: str) -> str:
        value = report.get(key)
        if value is True:
            return "Yes"
        if value is False:
            return "No"
        return "Unknown"

    region = report.get("PreferredDERP")
    derp = "Unknown"
    if type(region) is int and region > 0:
        derp = f"Region {region}"
        latencies = report.get("RegionLatency")
        if isinstance(latencies, Mapping):
            ns = latencies.get(str(region))
            if type(ns) is int and 0 <= ns < 2**63:
                derp += f" ({ns / 1_000_000:.1f} ms)"
    return "\n".join((
        f"UDP reachable: {answer('UDP')}",
        f"IPv4 STUN reply: {answer('IPv4')}",
        f"IPv6 STUN reply: {answer('IPv6')}",
        f"NAT mapping varies by destination: {answer('MappingVariesByDestIP')}",
        f"Captive portal detected: {answer('CaptivePortal')}",
        f"Preferred DERP: {derp}",
    ))


def check_tunnel_tls() -> None:
    """User-initiated IPv4 reachability check. Never retry on the default interface."""
    address = "1.1.1.1"
    context = ssl.create_default_context()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(5)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"tailscale0\0")
        sock.connect((address, 443))
        with context.wrap_socket(sock, server_hostname=address):
            pass
