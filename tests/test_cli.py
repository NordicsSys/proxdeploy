"""Tests for CLI commands (dry-run and argument validation)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import responses
from click.testing import CliRunner

from cli import main

BASE_URL = "https://pve.test:8006"
API = f"{BASE_URL}/api2/json"


@pytest.fixture()
def runner():
    return CliRunner()


@pytest.fixture()
def tmp_config(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(f"""\
proxmox:
  host: {BASE_URL}
  verify_ssl: false
  node: pve
  username: root@pam
  password: testpass
defaults:
  storage: local-lvm
  bridge: vmbr0
""")
    return cfg


@pytest.fixture()
def tmp_template(tmp_path):
    tpl = tmp_path / "test.yaml"
    tpl.write_text("""\
name: test-vm
memory: 2048
cores: 2
disk: 20
""")
    return tpl


@pytest.fixture()
def tmp_template_with_ci(tmp_path):
    tpl = tmp_path / "ci.yaml"
    tpl.write_text("""\
name: ci-vm
memory: 4096
cores: 4
disk: 40
os_image: debian-12-cloud
ci_user: admin
ci_ssh_keys:
  - ssh-rsa AAAA...
ci_ip_config: ip=dhcp
""")
    return tpl


class TestDryRun:
    def test_dry_run_valid(self, runner, tmp_config, tmp_template):
        result = runner.invoke(main, [
            "--no-color", "deploy",
            "-c", str(tmp_config),
            "-t", str(tmp_template),
            "--dry-run",
        ])
        assert result.exit_code == 0
        assert "Dry-run" in result.output
        assert "plan is valid" in result.output

    def test_dry_run_with_cloudinit(self, runner, tmp_config, tmp_template_with_ci):
        result = runner.invoke(main, [
            "--no-color", "deploy",
            "-c", str(tmp_config),
            "-t", str(tmp_template_with_ci),
            "--dry-run",
        ])
        assert result.exit_code == 0
        assert "Cloud-init" in result.output

    def test_dry_run_invalid_template(self, runner, tmp_config, tmp_path):
        bad = tmp_path / "bad.yaml"
        bad.write_text("name: x\ncores: 2\n")  # missing memory & disk
        result = runner.invoke(main, [
            "--no-color", "deploy",
            "-c", str(tmp_config),
            "-t", str(bad),
            "--dry-run",
        ])
        assert result.exit_code != 0
        assert "missing required" in result.output


class TestInputValidation:
    def test_bad_ssh_host(self, runner, tmp_config, tmp_template):
        result = runner.invoke(main, [
            "deploy", "-c", str(tmp_config), "-t", str(tmp_template),
            "--dry-run", "--ssh-host", "bad host!",
        ])
        assert result.exit_code != 0

    def test_ssh_port_range(self, runner, tmp_config, tmp_template):
        result = runner.invoke(main, [
            "deploy", "-c", str(tmp_config), "-t", str(tmp_template),
            "--dry-run", "--ssh-port", "99999",
        ])
        assert result.exit_code != 0


class TestDeploy:
    @responses.activate
    def test_full_deploy(self, runner, tmp_config, tmp_template):
        responses.add(responses.POST, f"{API}/access/ticket",
                      json={"data": {"ticket": "PVE:t", "CSRFPreventionToken": "c"}}, status=200)
        responses.add(responses.GET, f"{API}/nodes/pve/qemu",
                      json={"data": []}, status=200)
        responses.add(responses.GET, f"{API}/cluster/nextid",
                      json={"data": "200"}, status=200)
        responses.add(responses.POST, f"{API}/nodes/pve/qemu",
                      json={"data": None}, status=200)
        responses.add(responses.POST, f"{API}/nodes/pve/qemu/200/status/start",
                      json={"data": None}, status=200)

        result = runner.invoke(main, [
            "--no-color", "deploy",
            "-c", str(tmp_config),
            "-t", str(tmp_template),
        ])
        assert result.exit_code == 0
        assert "Created VM ID 200" in result.output
        assert "Started VM 200" in result.output


class TestList:
    @responses.activate
    def test_list_table(self, runner, tmp_config):
        responses.add(responses.POST, f"{API}/access/ticket",
                      json={"data": {"ticket": "PVE:t", "CSRFPreventionToken": "c"}}, status=200)
        responses.add(responses.GET, f"{API}/nodes/pve/qemu",
                      json={"data": [
                          {"vmid": 100, "name": "web", "status": "running", "maxmem": 2147483648, "cpus": 2},
                          {"vmid": 101, "name": "db", "status": "stopped", "maxmem": 4294967296, "cpus": 4},
                      ]}, status=200)

        result = runner.invoke(main, [
            "--no-color", "list", "-c", str(tmp_config),
        ])
        assert result.exit_code == 0
        assert "web" in result.output
        assert "db" in result.output

    @responses.activate
    def test_list_json(self, runner, tmp_config):
        responses.add(responses.POST, f"{API}/access/ticket",
                      json={"data": {"ticket": "PVE:t", "CSRFPreventionToken": "c"}}, status=200)
        responses.add(responses.GET, f"{API}/nodes/pve/qemu",
                      json={"data": [{"vmid": 100, "name": "web"}]}, status=200)

        result = runner.invoke(main, [
            "--no-color", "list", "-c", str(tmp_config), "--format", "json",
        ], catch_exceptions=False)
        assert result.exit_code == 0
        # Extract the JSON array from output (skip any log lines)
        output = result.output
        start = output.index("[")
        end = output.rindex("]") + 1
        parsed = json.loads(output[start:end])
        assert len(parsed) == 1


class TestDestroy:
    @responses.activate
    def test_destroy_with_force(self, runner, tmp_config):
        responses.add(responses.POST, f"{API}/access/ticket",
                      json={"data": {"ticket": "PVE:t", "CSRFPreventionToken": "c"}}, status=200)
        responses.add(responses.GET, f"{API}/nodes/pve/qemu/100/status/current",
                      json={"data": {"name": "test-vm", "status": "stopped"}}, status=200)
        responses.add(responses.DELETE, f"{API}/nodes/pve/qemu/100",
                      json={"data": None}, status=200)

        result = runner.invoke(main, [
            "--no-color", "destroy",
            "-c", str(tmp_config),
            "--vmid", "100",
            "--force",
        ])
        assert result.exit_code == 0
        assert "destroyed" in result.output
