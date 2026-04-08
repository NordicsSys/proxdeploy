"""
QEMU guest-agent helpers (discover guest network from the Proxmox API).
"""

from __future__ import annotations

import logging
from typing import Any, Iterable

from proxmox.api import ProxmoxAPIError, ProxmoxClient

logger = logging.getLogger(__name__)


def list_guest_ipv4s(client: ProxmoxClient, node: str, vmid: int) -> list[str]:
    """
    Return IPv4 addresses reported by the QEMU guest agent.

    Uses ``GET .../agent/network-get-interfaces``. Empty list if the agent is
    unavailable or reports no addresses.

    Args:
        client: Authenticated Proxmox client.
        node: Proxmox node name.
        vmid: QEMU guest ID.

    Returns:
        Deduped list of IPv4 strings (no fixed ordering).
    """
    path = f"/nodes/{node}/qemu/{vmid}/agent/network-get-interfaces"
    try:
        data = client.get_json(path)
    except ProxmoxAPIError as exc:
        logger.debug("Guest agent network-get-interfaces failed: %s", exc)
        return []

    interfaces = _unwrap_interfaces_payload(data)
    ips: list[str] = []
    for iface in interfaces:
        if not isinstance(iface, dict):
            continue
        for addr in _iter_ip_entries(iface.get("ip-addresses")):
            if not isinstance(addr, dict):
                continue
            if str(addr.get("ip-address-type", "")).lower() != "ipv4":
                continue
            ip = addr.get("ip-address")
            if not ip or ip == "127.0.0.1":
                continue
            ips.append(str(ip))

    # Stable order: RFC1918-ish first, then others (lexicographic)
    unique = sorted(set(ips), key=_ip_sort_key)
    return unique


def _unwrap_interfaces_payload(data: Any) -> Iterable[Any]:
    """Normalize API payloads that wrap the interface list in ``result``."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        res = data.get("result")
        if isinstance(res, list):
            return res
    return []


def _iter_ip_entries(raw: Any) -> Iterable[Any]:
    if isinstance(raw, list):
        return raw
    return []


def _ip_sort_key(ip: str) -> tuple[int, str]:
    """Prefer typical LAN addresses before link-local / unusual ranges."""
    if ip.startswith("169.254."):
        return (2, ip)
    parts = ip.split(".")
    if len(parts) == 4 and parts[0].isdigit():
        first = int(parts[0])
        if first in (10, 127):
            return (0, ip)
        if first == 172 and parts[1].isdigit() and 16 <= int(parts[1]) <= 31:
            return (0, ip)
        if first == 192 and parts[1] == "168":
            return (0, ip)
    return (1, ip)
