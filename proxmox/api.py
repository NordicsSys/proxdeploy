"""
Proxmox VE API client: authentication, session, HTTP helpers, retries, and timeouts.
"""

from __future__ import annotations

import json
import logging
import random
import time
from typing import Any, Mapping, MutableMapping, Optional, Tuple, Union

import requests
from requests.exceptions import ChunkedEncodingError, ConnectionError as RequestsConnectionError, Timeout

from proxmox.exceptions import (
    ProxmoxAPIError,
    ProxmoxAuthError,
    ProxmoxError,
    ProxmoxNetworkError,
    ProxmoxTimeoutError,
)
from proxmox.sanitize import sanitize_preview

logger = logging.getLogger(__name__)

__all__ = [
    "ProxmoxAPIError",
    "ProxmoxAuthError",
    "ProxmoxClient",
    "ProxmoxError",
    "ProxmoxNetworkError",
    "ProxmoxTimeoutError",
]

RETRIABLE_HTTP_STATUS: frozenset[int] = frozenset({500, 502, 503, 504, 429})


class ProxmoxClient:
    """
    HTTP client for Proxmox VE API2 (JSON).

    Features TLS verification toggle, connect/read timeouts, limited retries with
    exponential backoff for transient failures, and CSRF-aware POST requests.
    """

    def __init__(
        self,
        base_url: str,
        *,
        verify_ssl: bool = True,
        timeout: Union[float, Tuple[float, float]] = (15.0, 120.0),
        max_retries: int = 5,
        retry_backoff_base: float = 1.5,
        retry_max_wait: float = 30.0,
    ) -> None:
        """
        Args:
            base_url: Proxmox URL without trailing path, e.g. ``https://host:8006``.
            verify_ssl: Verify TLS certificates.
            timeout: Total seconds (legacy) or ``(connect, read)`` tuple for ``requests``.
            max_retries: Attempts per request for transient errors (minimum 1).
            retry_backoff_base: Multiplier for sleep duration between attempts.
            retry_max_wait: Cap in seconds for a single sleep between retries.
        """
        self.base_url = base_url.rstrip("/")
        self.verify_ssl = verify_ssl
        if isinstance(timeout, (int, float)):
            self._timeout: Tuple[float, float] = (min(15.0, float(timeout) / 3), float(timeout))
        else:
            self._timeout = (float(timeout[0]), float(timeout[1]))
        self._max_retries = max(1, int(max_retries))
        self._retry_backoff_base = float(retry_backoff_base)
        self._retry_max_wait = float(retry_max_wait)
        self._session = requests.Session()
        self._session.verify = verify_ssl
        self._csrf_token: Optional[str] = None

    @property
    def csrf_token(self) -> Optional[str]:
        return self._csrf_token

    def _backoff_delay(self, attempt: int) -> float:
        base = self._retry_backoff_base ** (attempt - 1)
        delay = min(self._retry_max_wait, base) + random.uniform(0.1, 0.6)
        return delay

    def _send_with_retries(
        self,
        method: str,
        url: str,
        log_path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        data: Optional[MutableMapping[str, Any]] = None,
        headers: Optional[MutableMapping[str, str]] = None,
    ) -> requests.Response:
        last_transport: Optional[BaseException] = None

        for attempt in range(1, self._max_retries + 1):
            try:
                response = self._session.request(
                    method,
                    url,
                    params=params,
                    data=data,
                    headers=dict(headers) if headers else None,
                    timeout=self._timeout,
                )
            except Timeout as exc:
                last_transport = exc
                logger.warning(
                    "Proxmox %s %s timed out (attempt %s/%s): %s",
                    method.upper(),
                    log_path,
                    attempt,
                    self._max_retries,
                    exc,
                )
            except RequestsConnectionError as exc:
                last_transport = exc
                logger.warning(
                    "Proxmox %s %s connection error (attempt %s/%s): %s",
                    method.upper(),
                    log_path,
                    attempt,
                    self._max_retries,
                    exc,
                )
            except ChunkedEncodingError as exc:
                last_transport = exc
                logger.warning(
                    "Proxmox %s %s incomplete response (attempt %s/%s): %s",
                    method.upper(),
                    log_path,
                    attempt,
                    self._max_retries,
                    exc,
                )
            else:
                if (
                    response.status_code in RETRIABLE_HTTP_STATUS
                    and attempt < self._max_retries
                ):
                    delay = self._backoff_delay(attempt)
                    logger.warning(
                        "Proxmox returned HTTP %s for %s %s (attempt %s/%s); retrying in %.1fs",
                        response.status_code,
                        method.upper(),
                        log_path,
                        attempt,
                        self._max_retries,
                        delay,
                    )
                    time.sleep(delay)
                    continue
                return response

            if attempt >= self._max_retries:
                break
            delay = self._backoff_delay(attempt)
            logger.info("Retrying %s %s in %.1fs", method.upper(), log_path, delay)
            time.sleep(delay)

        if isinstance(last_transport, Timeout):
            raise ProxmoxTimeoutError(
                f"Proxmox API request timed out after {self._max_retries} attempt(s): {method} {log_path}. "
                f"Check network reachability and increase proxmox.read_timeout / connect_timeout in config.yaml."
            ) from last_transport
        if last_transport is not None:
            raise ProxmoxNetworkError(
                f"Proxmox API unreachable after {self._max_retries} attempt(s): {method} {log_path}: {last_transport}"
            ) from last_transport
        raise ProxmoxNetworkError(
            f"Proxmox API request exhausted retries: {method} {log_path}"
        )

    def authenticate(self, username: str, password: str) -> None:
        url = f"{self.base_url}/api2/json/access/ticket"
        path = "/access/ticket"
        body = {"username": username, "password": password}
        logger.info("Proxmox API POST %s (user=%s)", path, username)
        logger.debug("Proxmox API POST %s body=%s", path, sanitize_preview(body))

        try:
            response = self._send_with_retries("POST", url, path, data=body, headers={})
        except ProxmoxTimeoutError as exc:
            raise ProxmoxAuthError(
                "Login request timed out. Check proxmox host connectivity and "
                "proxmox.connect_timeout / read_timeout in config.yaml."
            ) from exc
        except ProxmoxNetworkError as exc:
            raise ProxmoxAuthError(
                "Cannot reach Proxmox API after retries. Check proxmox.host, TLS, and firewall rules."
            ) from exc

        logger.debug(
            "Proxmox API POST %s HTTP %s raw=%s",
            path,
            response.status_code,
            _response_snippet(response),
        )

        if response.status_code != 200:
            logger.error(
                "Proxmox authentication HTTP %s: %s",
                response.status_code,
                _response_snippet(response),
            )
            raise ProxmoxAuthError(
                _format_http_error("Authentication failed", response),
                status_code=response.status_code,
                response=response,
            )

        payload = _safe_json(response)
        logger.debug("Proxmox API POST %s parsed=%s", path, sanitize_preview(payload))
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            logger.error("Proxmox authentication response missing data field")
            raise ProxmoxAuthError("Authentication response missing data", response=response)

        ticket = data.get("ticket")
        csrf = data.get("CSRFPreventionToken")
        if not ticket or not csrf:
            logger.error("Proxmox authentication response missing ticket or CSRF token")
            raise ProxmoxAuthError(
                "Authentication response missing ticket or CSRF token", response=response
            )

        self._csrf_token = csrf
        if "PVEAuthCookie" not in self._session.cookies:
            self._session.cookies.set(
                "PVEAuthCookie",
                ticket,
                domain="",
                path="/",
            )
        logger.info("Authentication successful")

    def get_json(self, path: str, *, params: Optional[Mapping[str, Any]] = None) -> Any:
        return self._request_json("GET", path, params=params)

    def post_json(self, path: str, *, data: Optional[MutableMapping[str, Any]] = None) -> Any:
        return self._request_json("POST", path, data=data or {})

    def delete_json(self, path: str, *, params: Optional[Mapping[str, Any]] = None) -> Any:
        return self._request_json("DELETE", path, params=params)

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        data: Optional[MutableMapping[str, Any]] = None,
    ) -> Any:
        if not path.startswith("/"):
            path = "/" + path
        url = f"{self.base_url}/api2/json{path}"
        headers: dict[str, str] = {}
        if method.upper() in {"POST", "PUT", "DELETE"} and self._csrf_token:
            headers["PVECSRFToken"] = self._csrf_token

        logger.info("Proxmox API %s %s", method.upper(), path)
        if logger.isEnabledFor(logging.DEBUG):
            header_log = dict(headers)
            if "PVECSRFToken" in header_log:
                header_log["PVECSRFToken"] = "<redacted>"
            logger.debug(
                "Proxmox API %s %s params=%s body=%s headers=%s",
                method.upper(),
                path,
                sanitize_preview(dict(params)) if params else None,
                sanitize_preview(dict(data)) if data else None,
                sanitize_preview(header_log) if header_log else None,
            )

        try:
            response = self._send_with_retries(
                method.upper(),
                url,
                path,
                params=params,
                data=data,
                headers=headers,
            )
        except ProxmoxTimeoutError as exc:
            raise ProxmoxAPIError(
                f"{method} {path} timed out after {self._max_retries} attempt(s). "
                "Increase proxmox.read_timeout or proxmox.connect_timeout if the cluster is slow."
            ) from exc
        except ProxmoxNetworkError as exc:
            raise ProxmoxAPIError(
                f"{method} {path}: API unreachable after retries: {exc}"
            ) from exc

        logger.debug(
            "Proxmox API %s %s HTTP %s raw=%s",
            method.upper(),
            path,
            response.status_code,
            _response_snippet(response),
        )

        if response.status_code == 401 or response.status_code == 403:
            logger.error(
                "Proxmox API %s %s HTTP %s (auth/session): %s",
                method.upper(),
                path,
                response.status_code,
                _response_snippet(response),
            )
            raise ProxmoxAuthError(
                _format_http_error(f"{method} {path}", response),
                status_code=response.status_code,
                response=response,
            )

        if response.status_code >= 400:
            logger.error(
                "Proxmox API %s %s HTTP %s: %s",
                method.upper(),
                path,
                response.status_code,
                _response_snippet(response),
            )
            raise ProxmoxAPIError(
                _format_http_error(f"{method} {path}", response),
                status_code=response.status_code,
                response=response,
            )

        payload = _safe_json(response)
        if not isinstance(payload, dict):
            logger.error("Proxmox API %s %s invalid JSON envelope", method.upper(), path)
            raise ProxmoxAPIError("Invalid JSON response", response=response)

        logger.debug("Proxmox API %s %s parsed=%s", method.upper(), path, sanitize_preview(payload))

        if payload.get("errors"):
            logger.error(
                "Proxmox API %s %s errors=%s",
                method.upper(),
                path,
                sanitize_preview(payload.get("errors")),
            )
            raise ProxmoxAPIError(f"API errors: {payload['errors']}", response=response)

        message = payload.get("message")
        if message and payload.get("data") is None:
            logger.error("Proxmox API %s %s message=%s", method.upper(), path, message)
            raise ProxmoxAPIError(str(message), response=response)

        return payload.get("data")


def _safe_json(response: requests.Response) -> Any:
    try:
        return response.json()
    except ValueError as exc:
        raise ProxmoxAPIError("Response is not valid JSON", response=response) from exc


def _response_snippet(response: requests.Response, *, max_len: int = 2400) -> str:
    text = response.text.strip()
    if not text:
        return "<empty body>"
    try:
        parsed = json.loads(text)
        return sanitize_preview(parsed, max_chars=max_len)
    except (TypeError, ValueError):
        return sanitize_preview(text[:max_len])


def _format_http_error(prefix: str, response: requests.Response) -> str:
    detail = response.text.strip()
    if len(detail) > 500:
        detail = detail[:500] + "..."
    if detail:
        return f"{prefix} (HTTP {response.status_code}): {detail}"
    return f"{prefix} (HTTP {response.status_code})"
