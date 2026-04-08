"""
Redact secrets from Proxmox API payloads before logging.
"""

from __future__ import annotations

import json
from typing import Any, FrozenSet, Mapping

# Substrings matched case-insensitively in dict keys.
_SENSITIVE_KEY_SUBSTRINGS: FrozenSet[str] = frozenset(
    (
        "password",
        "passwd",
        "secret",
        "ticket",
        "token",
        "csrf",
        "cookie",
        "authorization",
        "cred",
    )
)


def _key_sensitive(key: str) -> bool:
    k = key.lower()
    return any(part in k for part in _SENSITIVE_KEY_SUBSTRINGS)


def _redact_scalar(s: str, max_len: int) -> str:
    if s.startswith("PVE:") and len(s) > 12:
        return "<redacted PVE ticket>"
    if len(s) > max_len:
        return s[: max_len - 32] + f"...<truncated {len(s)} chars>"
    return s


def sanitize_for_log(
    obj: Any,
    *,
    max_str: int = 2048,
    max_list: int = 64,
    _depth: int = 0,
) -> Any:
    """
    Return a structure safe to log (secrets replaced, large values truncated).

    Suitable for JSON-like API responses and form bodies.
    """
    if _depth > 24:
        return "<max depth>"

    if obj is None or isinstance(obj, (bool, int, float)):
        return obj

    if isinstance(obj, str):
        return _redact_scalar(obj, max_str)

    if isinstance(obj, bytes):
        return f"<bytes len={len(obj)}>"

    if isinstance(obj, Mapping):
        out: dict[str, Any] = {}
        for key, val in obj.items():
            sk = str(key)
            if _key_sensitive(sk):
                out[sk] = "<redacted>"
            else:
                out[sk] = sanitize_for_log(val, max_str=max_str, max_list=max_list, _depth=_depth + 1)
        return out

    if isinstance(obj, (list, tuple)):
        items = list(obj)
        if len(items) > max_list:
            head = [
                sanitize_for_log(x, max_str=max_str, max_list=max_list, _depth=_depth + 1)
                for x in items[:max_list]
            ]
            return head + [f"<… {len(items) - max_list} more items …>"]
        return [sanitize_for_log(x, max_str=max_str, max_list=max_list, _depth=_depth + 1) for x in items]

    return _redact_scalar(repr(obj), max_str)


def sanitize_preview(obj: Any, *, max_chars: int = 4000) -> str:
    """Format sanitized data as a compact JSON string for log lines."""
    try:
        safe = sanitize_for_log(obj)
        text = json.dumps(safe, default=str, ensure_ascii=False)
    except (TypeError, ValueError):
        text = str(sanitize_for_log(repr(obj)))
    if len(text) > max_chars:
        return text[: max_chars - 20] + "…<truncated>"
    return text
