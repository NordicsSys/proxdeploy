"""Shared fixtures for proxdeploy tests."""

from __future__ import annotations

import json
from typing import Any, Dict

import pytest
import responses

BASE_URL = "https://pve.test:8006"
API = f"{BASE_URL}/api2/json"
USERNAME = "root@pam"
PASSWORD = "testpass"
NODE = "pve"


@pytest.fixture()
def mock_api():
    """Activate ``responses`` mock and register a successful auth endpoint."""
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        rsps.add(
            responses.POST,
            f"{API}/access/ticket",
            json={
                "data": {
                    "ticket": "PVE:root@pam:AAAA::fake-ticket",
                    "CSRFPreventionToken": "FAKE-CSRF",
                    "username": USERNAME,
                }
            },
            status=200,
        )
        yield rsps


@pytest.fixture()
def authed_client(mock_api):
    """Return a ProxmoxClient already authenticated against mock_api."""
    from proxmox.api import ProxmoxClient

    client = ProxmoxClient(BASE_URL, verify_ssl=False, max_retries=1)
    client.authenticate(USERNAME, PASSWORD)
    return client


@pytest.fixture()
def sample_config() -> Dict[str, Any]:
    return {
        "proxmox": {
            "host": BASE_URL,
            "verify_ssl": False,
            "node": NODE,
            "username": USERNAME,
            "password": PASSWORD,
        },
        "defaults": {
            "storage": "local-lvm",
            "memory": 2048,
            "cores": 2,
            "disk": 20,
            "bridge": "vmbr0",
            "ostype": "l26",
        },
    }
