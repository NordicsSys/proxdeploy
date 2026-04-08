"""
Cloud-init integration for Proxmox VE.

Configures cloud-init parameters on a VM via the Proxmox API so that the
guest auto-provisions user, SSH keys, and network on first boot.
"""

from __future__ import annotations

import logging
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, List, Optional

from proxmox.api import ProxmoxClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CloudInitConfig:
    """Parameters for cloud-init drive attached to a Proxmox VM."""

    user: Optional[str] = None
    password: Optional[str] = None
    ssh_authorized_keys: List[str] = field(default_factory=list)
    ip_config: str = "ip=dhcp"
    nameserver: Optional[str] = None
    searchdomain: Optional[str] = None


def apply_cloudinit(
    client: ProxmoxClient,
    node: str,
    vmid: int,
    storage: str,
    ci: CloudInitConfig,
) -> None:
    """
    Attach an ``ide2`` cloud-init drive and set cloud-init parameters on an
    existing VM.

    Must be called **before** first boot for initial provisioning.

    Args:
        client: Authenticated Proxmox client.
        node: Proxmox node name.
        vmid: Target VM ID.
        storage: Storage pool for the cloud-init image (e.g. ``local-lvm``).
        ci: Cloud-init parameters.
    """
    form: dict[str, Any] = {
        "ide2": f"{storage}:cloudinit",
    }

    if ci.user:
        form["ciuser"] = ci.user
    if ci.password:
        form["cipassword"] = ci.password
    if ci.ssh_authorized_keys:
        form["sshkeys"] = _encode_ssh_keys(ci.ssh_authorized_keys)
    if ci.ip_config:
        form["ipconfig0"] = ci.ip_config
    if ci.nameserver:
        form["nameserver"] = ci.nameserver
    if ci.searchdomain:
        form["searchdomain"] = ci.searchdomain

    logger.info("Applying cloud-init config to VM %s on node %s (user=%s)", vmid, node, ci.user)
    client.post_json(f"/nodes/{node}/qemu/{vmid}/config", data=form)
    logger.info("Cloud-init config applied to VM %s", vmid)


def import_disk_image(
    client: ProxmoxClient,
    node: str,
    vmid: int,
    storage: str,
    image_path: str,
) -> str:
    """
    Import a disk image into a VM using the Proxmox ``POST .../importdisk`` equivalent.

    For Proxmox VE 7+, disk import is typically done via ``qm importdisk`` on the
    node itself. This helper sets the ``scsi0`` to reference an already-uploaded
    image volume. The image must already exist on the Proxmox storage.

    Args:
        client: Authenticated Proxmox client.
        node: Proxmox node name.
        vmid: Target VM ID.
        storage: Storage pool (e.g. ``local``).
        image_path: Volume identifier or filename on ``storage`` (e.g.
                     ``local:iso/debian-12-genericcloud-amd64.qcow2``).

    Returns:
        The UPID string if the operation is async, or the volume ID.
    """
    form: dict[str, Any] = {
        "scsi0": f"{image_path},discard=on",
        "boot": "order=scsi0",
    }
    logger.info("Setting disk image for VM %s: %s", vmid, image_path)
    data = client.post_json(f"/nodes/{node}/qemu/{vmid}/config", data=form)
    result = str(data) if data else image_path
    logger.info("Disk image set for VM %s: %s", vmid, result)
    return result


def _encode_ssh_keys(keys: List[str]) -> str:
    """URL-encode SSH public keys (newline-separated) for ``sshkeys`` parameter."""
    joined = "\n".join(k.strip() for k in keys if k.strip())
    return urllib.parse.quote(joined, safe="")
