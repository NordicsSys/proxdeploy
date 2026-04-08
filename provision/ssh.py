"""
SSH connectivity checks and remote bash execution via Paramiko.
"""

from __future__ import annotations

import logging
import socket
import time
from pathlib import Path
from typing import Optional

import paramiko

from proxmox.exceptions import SSHProvisionError

logger = logging.getLogger(__name__)


def wait_for_ssh_port(host: str, port: int, *, deadline: float, poll: float = 2.0) -> None:
    """
    Block until ``host:port`` accepts TCP connections or ``deadline`` (monotonic time).

    Args:
        host: Target host.
        port: SSH port (usually 22).
        deadline: ``time.monotonic()`` value after which to time out.
        poll: Seconds between attempts.

    Raises:
        SSHProvisionError: On timeout.
    """
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=5):
                logger.info("TCP %s:%s is reachable", host, port)
                return
        except OSError as exc:
            logger.debug("TCP connect %s:%s: %s", host, port, exc)
        time.sleep(poll)
    raise SSHProvisionError(f"Timeout waiting for SSH port on {host}:{port}")


def _load_pkey(key_path: Path) -> paramiko.PKey:
    """Load a private key, trying common Paramiko parsers."""
    path = key_path.expanduser()
    if not path.is_file():
        raise SSHProvisionError(f"SSH private key not found: {path}")
    for loader in (
        paramiko.RSAKey.from_private_key_file,
        paramiko.Ed25519Key.from_private_key_file,
        paramiko.ECDSAKey.from_private_key_file,
    ):
        try:
            return loader(str(path))
        except paramiko.SSHException:
            continue
    raise SSHProvisionError(f"Unrecognized or encrypted key (provide agent or decrypt): {path}")


def run_remote_bash_script(
    host: str,
    port: int,
    ssh_user: str,
    script_path: Path,
    *,
    key_path: Optional[Path] = None,
    password: Optional[str] = None,
    connect_timeout: int = 15,
    banner_timeout: int = 30,
    auth_timeout: int = 30,
    trust_host_key: bool = True,
) -> None:
    """
    Connect over SSH and run a local bash file on the remote host via ``bash -s``.

    Args:
        host: Remote address.
        port: SSH port.
        ssh_user: Linux account to use.
        script_path: Local path to the script file (read and sent on stdin).
        key_path: Private key file (optional if ``password`` is set).
        password: SSH password (optional if ``key_path`` is set).
        connect_timeout: Paramiko connect timeout seconds.
        banner_timeout: Banner handshake timeout.
        auth_timeout: Authentication timeout.
        trust_host_key: If True, accept unknown host keys (typical for lab automation).

    Raises:
        SSHProvisionError: On connection or remote non-zero exit.
    """
    if not key_path and not password:
        raise SSHProvisionError("SSH authentication requires --ssh-key and/or PROXDEPLOY_SSH_PASSWORD (or --ssh-password)")

    try:
        script_bytes = script_path.read_bytes()
    except OSError as exc:
        raise SSHProvisionError(f"Cannot read script {script_path}: {exc}") from exc

    pkey: Optional[paramiko.PKey] = None
    if key_path is not None:
        pkey = _load_pkey(key_path)

    client = paramiko.SSHClient()
    if trust_host_key:
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    else:
        client.set_missing_host_key_policy(paramiko.RejectPolicy())

    logger.info("SSH connect %s@%s:%s (auth=%s)", ssh_user, host, port, "key" if pkey else "password")
    try:
        client.connect(
            hostname=host,
            port=port,
            username=ssh_user,
            pkey=pkey,
            password=password,
            allow_agent=False,
            look_for_keys=False,
            timeout=connect_timeout,
            banner_timeout=banner_timeout,
            auth_timeout=auth_timeout,
        )
    except (paramiko.SSHException, OSError, socket.error) as exc:
        logger.error("SSH connection to %s@%s:%s failed: %s", ssh_user, host, port, exc)
        raise SSHProvisionError(f"SSH connection failed: {exc}") from exc

    try:
        stdin, stdout, stderr = client.exec_command(
            "bash -s",
            get_pty=False,
        )
        try:
            stdin.write(script_bytes)
            stdin.channel.shutdown_write()
        except Exception as exc:  # pragma: no cover - defensive
            raise SSHProvisionError(f"Failed sending script to remote bash: {exc}") from exc

        out = stdout.read().decode(errors="replace")
        err = stderr.read().decode(errors="replace")
        exit_status = stdout.channel.recv_exit_status()
        if out.strip():
            logger.info("Remote stdout:\n%s", out.rstrip())
        if err.strip():
            if exit_status != 0:
                logger.error("Remote stderr:\n%s", err.rstrip())
            else:
                logger.info("Remote stderr:\n%s", err.rstrip())
        if exit_status != 0:
            raise SSHProvisionError(f"Remote script exited with status {exit_status}")
    finally:
        client.close()
