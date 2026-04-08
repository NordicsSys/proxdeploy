"""
Proxmox async-task (UPID) polling.

Many mutating Proxmox API calls return a UPID string representing a background
task.  ``wait_for_task`` polls until the task completes or the deadline expires.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

from proxmox.api import ProxmoxAPIError, ProxmoxClient

logger = logging.getLogger(__name__)


class TaskTimeoutError(ProxmoxAPIError):
    """Raised when a task does not finish within the allowed time."""

    pass


class TaskFailedError(ProxmoxAPIError):
    """Raised when a task completes with an error status."""

    pass


def wait_for_task(
    client: ProxmoxClient,
    node: str,
    upid: str,
    *,
    timeout: float = 300.0,
    poll: float = 2.0,
) -> str:
    """
    Poll ``GET /nodes/{node}/tasks/{upid}/status`` until the task finishes.

    Args:
        client: Authenticated client.
        node: Node the task is running on.
        upid: The ``UPID:…`` string returned by the API.
        timeout: Max seconds to wait.
        poll: Seconds between polls.

    Returns:
        The exit status string from the task (``"OK"`` on success).

    Raises:
        TaskTimeoutError: If the task hasn't completed within ``timeout``.
        TaskFailedError: If the task finished with a non-OK status.
    """
    deadline = time.monotonic() + timeout
    path = f"/nodes/{node}/tasks/{upid}/status"
    last_status: Optional[str] = None

    while time.monotonic() < deadline:
        data = client.get_json(path)
        if not isinstance(data, dict):
            logger.debug("task status response not a dict: %r", data)
            time.sleep(poll)
            continue

        status = data.get("status", "")
        last_status = str(status)

        if status == "stopped":
            exit_status = str(data.get("exitstatus", ""))
            if exit_status == "OK":
                logger.info("Task %s completed successfully", upid)
                return exit_status
            logger.error("Task %s failed: exitstatus=%s", upid, exit_status)
            raise TaskFailedError(
                f"Proxmox task failed (exitstatus={exit_status!r}): {upid}"
            )

        logger.debug("Task %s status=%s, waiting...", upid, status)
        time.sleep(poll)

    raise TaskTimeoutError(
        f"Proxmox task did not finish within {timeout}s (last status={last_status!r}): {upid}"
    )
