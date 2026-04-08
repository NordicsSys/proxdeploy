"""Tests for ProxmoxClient (auth, retries, error handling)."""

from __future__ import annotations

import json

import pytest
import responses

from proxmox.api import ProxmoxClient, ProxmoxAuthError, ProxmoxAPIError
from proxmox.exceptions import ProxmoxTimeoutError

BASE_URL = "https://pve.test:8006"
API = f"{BASE_URL}/api2/json"


@responses.activate
def test_auth_success():
    responses.add(
        responses.POST,
        f"{API}/access/ticket",
        json={"data": {"ticket": "PVE:t", "CSRFPreventionToken": "csrf-tok"}},
        status=200,
    )
    client = ProxmoxClient(BASE_URL, verify_ssl=False, max_retries=1)
    client.authenticate("root@pam", "secret")
    assert client.csrf_token == "csrf-tok"


@responses.activate
def test_auth_bad_password():
    responses.add(
        responses.POST,
        f"{API}/access/ticket",
        json={"data": None},
        status=401,
    )
    client = ProxmoxClient(BASE_URL, verify_ssl=False, max_retries=1)
    with pytest.raises(ProxmoxAuthError):
        client.authenticate("root@pam", "wrong")


@responses.activate
def test_get_json_success():
    responses.add(
        responses.POST, f"{API}/access/ticket",
        json={"data": {"ticket": "PVE:t", "CSRFPreventionToken": "c"}},
        status=200,
    )
    responses.add(
        responses.GET, f"{API}/cluster/nextid",
        json={"data": "105"},
        status=200,
    )
    client = ProxmoxClient(BASE_URL, verify_ssl=False, max_retries=1)
    client.authenticate("root@pam", "x")
    result = client.get_json("/cluster/nextid")
    assert result == "105"


@responses.activate
def test_retry_on_500():
    responses.add(
        responses.POST, f"{API}/access/ticket",
        json={"data": {"ticket": "PVE:t", "CSRFPreventionToken": "c"}},
        status=200,
    )
    responses.add(responses.GET, f"{API}/nodes/pve/qemu", status=500, body="error")
    responses.add(
        responses.GET, f"{API}/nodes/pve/qemu",
        json={"data": [{"vmid": 100, "name": "test"}]},
        status=200,
    )
    client = ProxmoxClient(BASE_URL, verify_ssl=False, max_retries=3,
                           retry_backoff_base=1.0, retry_max_wait=0.1)
    client.authenticate("root@pam", "x")
    data = client.get_json("/nodes/pve/qemu")
    assert isinstance(data, list)
    assert len(responses.calls) == 3  # 1 auth + 1 fail + 1 success


@responses.activate
def test_api_errors_field():
    responses.add(
        responses.POST, f"{API}/access/ticket",
        json={"data": {"ticket": "PVE:t", "CSRFPreventionToken": "c"}},
        status=200,
    )
    responses.add(
        responses.POST, f"{API}/nodes/pve/qemu",
        json={"data": None, "errors": {"vmid": "already exists"}},
        status=200,
    )
    client = ProxmoxClient(BASE_URL, verify_ssl=False, max_retries=1)
    client.authenticate("root@pam", "x")
    with pytest.raises(ProxmoxAPIError, match="already exists"):
        client.post_json("/nodes/pve/qemu", data={"vmid": 100})
