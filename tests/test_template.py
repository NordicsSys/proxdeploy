"""Tests for template validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from proxmox.template import TemplateValidationError, validate_template

FAKE_PATH = Path("test.yaml")


class TestRequiredFields:
    def test_valid_minimal(self):
        tpl = validate_template(
            {"name": "vm1", "memory": 2048, "cores": 2, "disk": 20},
            template_path=FAKE_PATH,
        )
        assert tpl.name == "vm1"
        assert tpl.memory == 2048
        assert tpl.cores == 2
        assert tpl.disk == 20

    def test_missing_name(self):
        with pytest.raises(TemplateValidationError, match="missing required"):
            validate_template(
                {"memory": 2048, "cores": 2, "disk": 20},
                template_path=FAKE_PATH,
            )

    def test_missing_disk(self):
        with pytest.raises(TemplateValidationError, match="'disk'"):
            validate_template(
                {"name": "x", "memory": 2048, "cores": 2},
                template_path=FAKE_PATH,
            )


class TestUnknownFields:
    def test_unknown_rejected(self):
        with pytest.raises(TemplateValidationError, match="unknown field"):
            validate_template(
                {"name": "x", "memory": 2048, "cores": 2, "disk": 10, "bogus": True},
                template_path=FAKE_PATH,
            )


class TestTypes:
    def test_memory_must_be_int(self):
        with pytest.raises(TemplateValidationError, match="integer"):
            validate_template(
                {"name": "x", "memory": "lots", "cores": 2, "disk": 10},
                template_path=FAKE_PATH,
            )

    def test_memory_too_low(self):
        with pytest.raises(TemplateValidationError, match="at least 16"):
            validate_template(
                {"name": "x", "memory": 8, "cores": 2, "disk": 10},
                template_path=FAKE_PATH,
            )

    def test_bool_rejected_as_int(self):
        with pytest.raises(TemplateValidationError, match="boolean"):
            validate_template(
                {"name": "x", "memory": True, "cores": 2, "disk": 10},
                template_path=FAKE_PATH,
            )


class TestOptionalFields:
    def test_os_image_none(self):
        tpl = validate_template(
            {"name": "x", "memory": 2048, "cores": 2, "disk": 10},
            template_path=FAKE_PATH,
        )
        assert tpl.os_image is None

    def test_os_image_string(self):
        tpl = validate_template(
            {"name": "x", "memory": 2048, "cores": 2, "disk": 10,
             "os_image": "debian-12-cloud"},
            template_path=FAKE_PATH,
        )
        assert tpl.os_image == "debian-12-cloud"


class TestCloudInitFields:
    def test_ci_fields_accepted(self):
        tpl = validate_template(
            {"name": "x", "memory": 2048, "cores": 2, "disk": 10,
             "ci_user": "admin", "ci_ssh_keys": ["ssh-rsa AAAA..."],
             "ci_ip_config": "ip=dhcp"},
            template_path=FAKE_PATH,
        )
        assert tpl.ci_user == "admin"
        assert tpl.ci_ssh_keys == ["ssh-rsa AAAA..."]
        assert tpl.ci_ip_config == "ip=dhcp"

    def test_ci_ssh_keys_as_string(self):
        tpl = validate_template(
            {"name": "x", "memory": 2048, "cores": 2, "disk": 10,
             "ci_ssh_keys": "ssh-rsa BBBB"},
            template_path=FAKE_PATH,
        )
        assert tpl.ci_ssh_keys == ["ssh-rsa BBBB"]
