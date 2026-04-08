"""Tests for config.yaml validation."""

from __future__ import annotations

import pytest

from proxmox.config_validate import validate_config
from proxmox.exceptions import ConfigurationError


def _minimal(**overrides):
    cfg = {
        "proxmox": {
            "host": "https://pve.test:8006",
            "node": "pve",
            "username": "root@pam",
        }
    }
    cfg["proxmox"].update(overrides)
    return cfg


class TestValidUrl:
    def test_https_ok(self):
        result = validate_config(_minimal())
        assert result["proxmox"]["host"] == "https://pve.test:8006"

    def test_http_ok(self):
        result = validate_config(_minimal(host="http://pve:8006"))
        assert result["proxmox"]["host"] == "http://pve:8006"

    def test_ftp_rejected(self):
        with pytest.raises(ConfigurationError, match="https://"):
            validate_config(_minimal(host="ftp://pve:8006"))

    def test_embedded_credentials_rejected(self):
        with pytest.raises(ConfigurationError, match="credentials"):
            validate_config(_minimal(host="https://user:pass@pve:8006"))


class TestUsername:
    def test_valid_realm(self):
        result = validate_config(_minimal(username="admin@pve"))
        assert result["proxmox"]["username"] == "admin@pve"

    def test_no_realm_rejected(self):
        with pytest.raises(ConfigurationError, match="user@realm"):
            validate_config(_minimal(username="root"))


class TestNode:
    def test_valid(self):
        result = validate_config(_minimal(node="node-01"))
        assert result["proxmox"]["node"] == "node-01"

    def test_empty_rejected(self):
        with pytest.raises(ConfigurationError, match="non-empty"):
            validate_config(_minimal(node=""))


class TestUnknownTopLevel:
    def test_rejected(self):
        cfg = _minimal()
        cfg["extra_stuff"] = True
        with pytest.raises(ConfigurationError, match="unknown top-level"):
            validate_config(cfg)


class TestRetrySettings:
    def test_max_retries_valid(self):
        result = validate_config(_minimal(max_retries=3))
        assert result["proxmox"]["max_retries"] == 3

    def test_max_retries_out_of_range(self):
        with pytest.raises(ConfigurationError, match="between"):
            validate_config(_minimal(max_retries=0))
