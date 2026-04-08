"""Tests for VM operations."""

from __future__ import annotations

import json

import pytest
import responses

from proxmox.vm import VMCreateSpec, VMCreateResult, create_kvm, start_vm, list_vms, vm_exists

BASE_URL = "https://pve.test:8006"
API = f"{BASE_URL}/api2/json"
NODE = "pve"


@pytest.fixture()
def client():
    from proxmox.api import ProxmoxClient
    with responses.RequestsMock() as rsps:
        rsps.add(responses.POST, f"{API}/access/ticket",
                 json={"data": {"ticket": "PVE:t", "CSRFPreventionToken": "c"}}, status=200)
        c = ProxmoxClient(BASE_URL, verify_ssl=False, max_retries=1)
        c.authenticate("root@pam", "x")
        yield c, rsps


def test_create_kvm_returns_upid(client):
    c, rsps = client
    rsps.add(responses.GET, f"{API}/cluster/nextid", json={"data": "200"}, status=200)
    rsps.add(responses.POST, f"{API}/nodes/{NODE}/qemu",
             json={"data": f"UPID:{NODE}:00001:task"}, status=200)

    spec = VMCreateSpec(name="test", memory=2048, cores=2, disk_gb=20,
                        bridge="vmbr0", storage="local-lvm")
    result = create_kvm(c, NODE, spec)
    assert isinstance(result, VMCreateResult)
    assert result.vmid == 200
    assert result.upid is not None
    assert result.upid.startswith("UPID:")


def test_create_kvm_with_fixed_vmid(client):
    c, rsps = client
    rsps.add(responses.POST, f"{API}/nodes/{NODE}/qemu",
             json={"data": None}, status=200)

    spec = VMCreateSpec(name="fixed", memory=1024, cores=1, disk_gb=10,
                        bridge="vmbr0", storage="local-lvm", vmid=555)
    result = create_kvm(c, NODE, spec)
    assert result.vmid == 555


def test_spec_validation():
    spec = VMCreateSpec(name="", memory=2048, cores=2, disk_gb=20,
                        bridge="vmbr0", storage="local-lvm")
    with pytest.raises(ValueError, match="name is required"):
        spec.validate()


def test_list_vms(client):
    c, rsps = client
    rsps.add(responses.GET, f"{API}/nodes/{NODE}/qemu",
             json={"data": [{"vmid": 100, "name": "a"}, {"vmid": 101, "name": "b"}]},
             status=200)
    vms = list_vms(c, NODE)
    assert len(vms) == 2


def test_vm_exists_found(client):
    c, rsps = client
    rsps.add(responses.GET, f"{API}/nodes/{NODE}/qemu",
             json={"data": [{"vmid": 100, "name": "target"}]}, status=200)
    result = vm_exists(c, NODE, "target")
    assert result == 100


def test_vm_exists_not_found(client):
    c, rsps = client
    rsps.add(responses.GET, f"{API}/nodes/{NODE}/qemu",
             json={"data": [{"vmid": 100, "name": "other"}]}, status=200)
    result = vm_exists(c, NODE, "target")
    assert result is None
