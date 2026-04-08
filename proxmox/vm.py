"""
KVM (QEMU) VM operations via Proxmox API.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, List, Optional

from proxmox.api import ProxmoxClient, ProxmoxAPIError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VMCreateSpec:
    """Parameters required to create a new KVM."""

    name: str
    memory: int
    cores: int
    disk_gb: int
    bridge: str
    storage: str
    vmid: Optional[int] = None
    ostype: str = "l26"

    def validate(self) -> None:
        if not self.name:
            raise ValueError("VM name is required")
        if self.memory < 16:
            raise ValueError("memory must be at least 16 MB")
        if self.cores < 1:
            raise ValueError("cores must be >= 1")
        if self.disk_gb < 1:
            raise ValueError("disk size must be >= 1 GB")
        if not self.bridge:
            raise ValueError("network bridge is required")
        if not self.storage:
            raise ValueError("storage pool is required")


@dataclass(frozen=True)
class VMCreateResult:
    """Result of a create_kvm call."""

    vmid: int
    upid: Optional[str] = None


def next_free_vmid(client: ProxmoxClient) -> int:
    data = client.get_json("/cluster/nextid")
    if data is None:
        raise ProxmoxAPIError("cluster/nextid returned empty data")
    return int(data)


def create_kvm(client: ProxmoxClient, node: str, spec: VMCreateSpec) -> VMCreateResult:
    """
    Create a new QEMU/KVM VM on ``node``.

    Returns:
        VMCreateResult with vmid and optional UPID for task polling.
    """
    spec.validate()
    vmid = spec.vmid if spec.vmid is not None else next_free_vmid(client)

    scsi0 = f"{spec.storage}:{spec.disk_gb},format=qcow2"
    net0 = f"virtio,bridge={spec.bridge}"

    form: dict[str, Any] = {
        "vmid": vmid,
        "name": spec.name,
        "memory": spec.memory,
        "cores": spec.cores,
        "ostype": spec.ostype,
        "scsi0": scsi0,
        "boot": "order=scsi0",
        "agent": "enabled=1",
        "net0": net0,
    }

    logger.info(
        "Creating VM %s on node %s (memory=%s MB, cores=%s, disk=%s on %s, bridge=%s)",
        vmid, node, spec.memory, spec.cores, spec.disk_gb, spec.storage, spec.bridge,
    )
    data = client.post_json(f"/nodes/{node}/qemu", data=form)

    upid: Optional[str] = None
    if isinstance(data, str) and data.startswith("UPID:"):
        upid = data
        logger.info("VM create running as task %s (vmid %s)", upid, vmid)

    return VMCreateResult(vmid=vmid, upid=upid)


def start_vm(client: ProxmoxClient, node: str, vmid: int) -> Optional[str]:
    """
    Start a VM. Returns the UPID if the operation is async, else None.
    """
    logger.info("Starting VM %s on node %s", vmid, node)
    data = client.post_json(f"/nodes/{node}/qemu/{vmid}/status/start", data={})
    upid: Optional[str] = None
    if isinstance(data, str) and data.startswith("UPID:"):
        upid = data
    logger.info("Start requested for VM %s (upid=%s)", vmid, upid)
    return upid


def stop_vm(client: ProxmoxClient, node: str, vmid: int) -> Optional[str]:
    """Stop a VM. Returns the UPID if async."""
    logger.info("Stopping VM %s on node %s", vmid, node)
    data = client.post_json(f"/nodes/{node}/qemu/{vmid}/status/stop", data={})
    upid: Optional[str] = None
    if isinstance(data, str) and data.startswith("UPID:"):
        upid = data
    logger.info("Stop requested for VM %s (upid=%s)", vmid, upid)
    return upid


def destroy_vm(client: ProxmoxClient, node: str, vmid: int, *, purge: bool = True) -> Optional[str]:
    """Delete a VM. Returns UPID if async."""
    logger.info("Destroying VM %s on node %s (purge=%s)", vmid, node, purge)
    params: dict[str, Any] = {}
    if purge:
        params["purge"] = 1
        params["destroy-unreferenced-disks"] = 1
    data = client.delete_json(f"/nodes/{node}/qemu/{vmid}", params=params)
    upid: Optional[str] = None
    if isinstance(data, str) and data.startswith("UPID:"):
        upid = data
    logger.info("Destroy requested for VM %s (upid=%s)", vmid, upid)
    return upid


def list_vms(client: ProxmoxClient, node: str) -> List[dict[str, Any]]:
    """List all QEMU VMs on a node."""
    data = client.get_json(f"/nodes/{node}/qemu")
    if not isinstance(data, list):
        return []
    return data


def get_vm_status(client: ProxmoxClient, node: str, vmid: int) -> dict[str, Any]:
    """Get current status of a VM."""
    data = client.get_json(f"/nodes/{node}/qemu/{vmid}/status/current")
    if not isinstance(data, dict):
        return {}
    return data


def vm_exists(client: ProxmoxClient, node: str, name: str) -> Optional[int]:
    """Check if a VM with this name exists. Returns vmid if found, None otherwise."""
    vms = list_vms(client, node)
    for vm in vms:
        if isinstance(vm, dict) and vm.get("name") == name:
            return int(vm.get("vmid", 0))
    return None
