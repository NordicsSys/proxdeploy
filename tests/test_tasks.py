"""Tests for UPID task polling."""

from __future__ import annotations

import pytest
import responses

from proxmox.tasks import wait_for_task, TaskFailedError, TaskTimeoutError

BASE_URL = "https://pve.test:8006"
API = f"{BASE_URL}/api2/json"
NODE = "pve"
UPID = "UPID:pve:00001234:00ABCDEF:12345678:qmcreate:100:root@pam:"


@pytest.fixture()
def client():
    from proxmox.api import ProxmoxClient
    with responses.RequestsMock() as rsps:
        rsps.add(responses.POST, f"{API}/access/ticket",
                 json={"data": {"ticket": "PVE:t", "CSRFPreventionToken": "c"}}, status=200)
        c = ProxmoxClient(BASE_URL, verify_ssl=False, max_retries=1)
        c.authenticate("root@pam", "x")
        yield c, rsps


def test_task_completes_ok(client):
    c, rsps = client
    rsps.add(responses.GET, f"{API}/nodes/{NODE}/tasks/{UPID}/status",
             json={"data": {"status": "running"}}, status=200)
    rsps.add(responses.GET, f"{API}/nodes/{NODE}/tasks/{UPID}/status",
             json={"data": {"status": "stopped", "exitstatus": "OK"}}, status=200)

    result = wait_for_task(c, NODE, UPID, timeout=10, poll=0.01)
    assert result == "OK"


def test_task_fails(client):
    c, rsps = client
    rsps.add(responses.GET, f"{API}/nodes/{NODE}/tasks/{UPID}/status",
             json={"data": {"status": "stopped", "exitstatus": "ERROR: storage full"}},
             status=200)

    with pytest.raises(TaskFailedError, match="storage full"):
        wait_for_task(c, NODE, UPID, timeout=10, poll=0.01)


def test_task_timeout(client):
    c, rsps = client
    rsps.add(responses.GET, f"{API}/nodes/{NODE}/tasks/{UPID}/status",
             json={"data": {"status": "running"}}, status=200)

    with pytest.raises(TaskTimeoutError, match="did not finish"):
        wait_for_task(c, NODE, UPID, timeout=0.05, poll=0.01)
