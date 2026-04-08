"""
Validate and normalize ``config.yaml`` structure before use.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, MutableMapping, NoReturn, Tuple
from urllib.parse import urlparse

from proxmox.exceptions import ConfigurationError

ALLOWED_TOP_LEVEL: frozenset[str] = frozenset({"proxmox", "defaults"})

_FLOAT_RANGE_CONNECT = (3.0, 120.0)
_FLOAT_RANGE_READ = (10.0, 600.0)
_INT_RETRIES = (1, 15)
_FLOAT_BACKOFF = (1.0, 10.0)
_FLOAT_MAX_WAIT = (1.0, 120.0)


def _err(message: str) -> NoReturn:
    raise ConfigurationError(message) from None


def _as_bool(raw: Any, field: str) -> bool:
    if isinstance(raw, bool):
        return raw
    if raw in (None, ""):
        _err(f"config.proxmox.{field}: expected boolean, got empty value")
    if isinstance(raw, (int, float)) and raw in (0, 1):
        return bool(int(raw))
    if isinstance(raw, str):
        lowered = raw.strip().lower()
        if lowered in ("true", "1", "yes", "on"):
            return True
        if lowered in ("false", "0", "no", "off"):
            return False
    _err(f"config.proxmox.{field}: expected boolean, got {raw!r}")


def _as_float_in_range(raw: Any, field: str, low: float, high: float) -> float:
    if raw is None:
        _err(f"config.proxmox.{field}: value is required when set")
    if isinstance(raw, bool):
        _err(f"config.proxmox.{field}: expected number, got boolean")
    try:
        fv = float(raw)
    except (TypeError, ValueError):
        _err(f"config.proxmox.{field}: expected number, got {raw!r}")
    if fv < low or fv > high:
        _err(f"config.proxmox.{field}: must be between {low} and {high}, got {fv}")
    return fv


def _as_int_in_range(raw: Any, field: str, low: int, high: int) -> int:
    if isinstance(raw, bool):
        _err(f"config.proxmox.{field}: expected integer, got boolean")
    try:
        iv = int(raw)
    except (TypeError, ValueError):
        _err(f"config.proxmox.{field}: expected integer, got {raw!r}")
    if iv < low or iv > high:
        _err(f"config.proxmox.{field}: must be between {low} and {high}, got {iv}")
    return iv


def _validate_url(host_raw: str) -> str:
    host = host_raw.strip()
    if not host:
        _err("config.proxmox.host: must be a non-empty URL (e.g. https://pve.example:8006)")
    if "\n" in host or "\r" in host:
        _err("config.proxmox.host: contains invalid characters")
    parsed = urlparse(host)
    if parsed.scheme not in ("http", "https"):
        _err(
            "config.proxmox.host: URL must start with https:// or http:// "
            f"(got scheme {parsed.scheme!r})"
        )
    if not parsed.hostname:
        _err("config.proxmox.host: missing hostname in URL")
    if "@" in parsed.netloc and parsed.username:
        _err(
            "config.proxmox.host: credentials must not be embedded in the URL; "
            "use proxmox.username and PROXDEPLOY_PASSWORD instead."
        )
    return host.rstrip("/")


_USERNAME_REALM = re.compile(r"^[^\s@]+@[^\s@]+$")


def _validate_username(username_raw: str) -> str:
    u = username_raw.strip()
    if not u:
        _err("config.proxmox.username: must be non-empty (e.g. root@pam)")
    if not _USERNAME_REALM.match(u):
        _err(
            "config.proxmox.username: expected form 'user@realm' (e.g. root@pam), "
            f"got {u!r}"
        )
    return u


def _validate_node(node_raw: str) -> str:
    n = node_raw.strip()
    if not n:
        _err("config.proxmox.node: must be non-empty (Proxmox node name as in the UI)")
    if len(n) > 128:
        _err("config.proxmox.node: value is too long")
    if not re.match(r"^[a-zA-Z0-9][a-zA-Z0-9._\-]*$", n):
        _err(
            "config.proxmox.node: use letters, digits, dots, underscores, hyphens "
            f"(first character alphanumeric); got {n!r}"
        )
    return n


def validate_config(cfg: Mapping[str, Any]) -> MutableMapping[str, Any]:
    """
    Validate top-level keys and ``proxmox`` section; return a shallow-normalized copy.

    Optional ``proxmox`` keys:
        - ``connect_timeout`` (seconds)
        - ``read_timeout`` (seconds)
        - ``max_retries`` (1–15)
        - ``retry_backoff_base`` (multiplier per attempt)
        - ``retry_max_wait`` (cap per sleep, seconds)
    """
    if not isinstance(cfg, Mapping):
        _err("config root must be a mapping (object)")

    unknown = set(cfg.keys()) - ALLOWED_TOP_LEVEL
    if unknown:
        _err(
            "unknown top-level config key(s): "
            f"{', '.join(sorted(repr(k) for k in unknown))}. Allowed: {sorted(ALLOWED_TOP_LEVEL)}"
        )

    px = cfg.get("proxmox")
    if not isinstance(px, Mapping):
        _err("config.proxmox must be a mapping")

    out: MutableMapping[str, Any] = dict(cfg)
    proxmox_out: MutableMapping[str, Any] = dict(px)

    proxmox_out["host"] = _validate_url(str(proxmox_out.get("host") or ""))
    proxmox_out["verify_ssl"] = _as_bool(proxmox_out.get("verify_ssl", True), "verify_ssl")
    proxmox_out["node"] = _validate_node(str(proxmox_out.get("node") or ""))
    proxmox_out["username"] = _validate_username(str(proxmox_out.get("username") or ""))

    # Optional tuning (defaults match ProxmoxClient)
    if "connect_timeout" in proxmox_out:
        proxmox_out["connect_timeout"] = _as_float_in_range(
            proxmox_out["connect_timeout"], "connect_timeout", *_FLOAT_RANGE_CONNECT
        )
    if "read_timeout" in proxmox_out:
        proxmox_out["read_timeout"] = _as_float_in_range(
            proxmox_out["read_timeout"], "read_timeout", *_FLOAT_RANGE_READ
        )
    if "max_retries" in proxmox_out:
        proxmox_out["max_retries"] = _as_int_in_range(
            proxmox_out["max_retries"], "max_retries", *_INT_RETRIES
        )
    if "retry_backoff_base" in proxmox_out:
        proxmox_out["retry_backoff_base"] = _as_float_in_range(
            proxmox_out["retry_backoff_base"], "retry_backoff_base", *_FLOAT_BACKOFF
        )
    if "retry_max_wait" in proxmox_out:
        proxmox_out["retry_max_wait"] = _as_float_in_range(
            proxmox_out["retry_max_wait"], "retry_max_wait", *_FLOAT_MAX_WAIT
        )

    out["proxmox"] = proxmox_out

    defaults = out.get("defaults")
    if defaults is not None and not isinstance(defaults, Mapping):
        _err("config.defaults must be a mapping when present")

    return out


def client_timeout_tuple(proxmox: Mapping[str, Any]) -> Tuple[float, float]:
    """Return (connect_timeout, read_timeout) for ``requests``."""
    connect = float(proxmox.get("connect_timeout", 15.0))
    read = float(proxmox.get("read_timeout", 120.0))
    return connect, read


def client_retry_settings(proxmox: Mapping[str, Any]) -> Tuple[int, float, float]:
    """Return max_retries, backoff_base, max_wait."""
    return (
        int(proxmox.get("max_retries", 5)),
        float(proxmox.get("retry_backoff_base", 1.5)),
        float(proxmox.get("retry_max_wait", 30.0)),
    )
