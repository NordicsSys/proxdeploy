"""
Explicit exception types for ProxDeploy (user-facing messages + logging).
"""

from __future__ import annotations

from typing import Any, Optional


class ProxDeployError(Exception):
    """Base error for recoverable ProxDeploy failures."""

    exit_code: int = 1

    def user_message(self) -> str:
        return str(self)


class ConfigurationError(ProxDeployError):
    """Invalid ``config.yaml`` or environment combination."""

    exit_code = 2


class ProxmoxError(ProxDeployError):
    """Proxmox API or transport failure."""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        response: Any = None,
        transient: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response = response
        self.transient = transient


class ProxmoxAuthError(ProxmoxError):
    """Authentication or authorization failed (do not blindly retry)."""

    exit_code = 3


class ProxmoxAPIError(ProxmoxError):
    """HTTP or API payload error after a successful transport round-trip."""

    pass


class ProxmoxTimeoutError(ProxmoxError):
    """Request timed out (possibly transient)."""

    transient = True


class ProxmoxNetworkError(ProxmoxError):
    """Connection errors or exhaustion of retries."""

    transient = True


class SSHProvisionError(ProxDeployError):
    """Post-boot SSH provisioning failed (connect, auth, or remote script)."""

    exit_code = 4
