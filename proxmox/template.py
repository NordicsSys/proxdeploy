"""
Deployment template parsing and validation.

Templates declare VM resources and optional provisioning hints. Unknown keys
are rejected so typos fail fast before any Proxmox API calls.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, FrozenSet, List, Mapping, NoReturn, Optional

from proxmox.exceptions import ConfigurationError


class TemplateValidationError(ConfigurationError):
    """Raised when a template file fails validation."""


# Required in every template (explicit values; not inferred from config).
REQUIRED_FIELDS: FrozenSet[str] = frozenset({"name", "memory", "cores", "disk"})

# Supported optional fields (documented contract).
OPTIONAL_FIELDS: FrozenSet[str] = frozenset({"os_image", "script"})

# Cloud-init optional fields.
CLOUDINIT_FIELDS: FrozenSet[str] = frozenset(
    {"ci_user", "ci_password", "ci_ssh_keys", "ci_ip_config", "ci_nameserver", "ci_searchdomain"}
)

# Extra keys allowed for Proxmox / SSH overrides (backward compatible).
EXTENSION_FIELDS: FrozenSet[str] = frozenset(
    {"bridge", "storage", "ostype", "vmid", "ssh_host", "ssh_password"}
)

ALLOWED_FIELDS: FrozenSet[str] = REQUIRED_FIELDS | OPTIONAL_FIELDS | CLOUDINIT_FIELDS | EXTENSION_FIELDS


@dataclass(frozen=True)
class ValidatedTemplate:
    """Normalized, validated deployment template."""

    name: str
    memory: int
    cores: int
    disk: int
    os_image: Optional[str]
    script: Optional[str]
    script_resolved_path: Optional[Path]
    bridge: Optional[str]
    storage: Optional[str]
    ostype: Optional[str]
    vmid: Optional[int]
    ssh_host: Optional[str]
    ssh_password: Optional[str]
    ci_user: Optional[str]
    ci_password: Optional[str]
    ci_ssh_keys: List[str]
    ci_ip_config: Optional[str]
    ci_nameserver: Optional[str]
    ci_searchdomain: Optional[str]


def _prefix(template_file: Path) -> str:
    return f"template {template_file.name!r}"


def _err(template_file: Path, message: str) -> NoReturn:
    raise TemplateValidationError(f"{_prefix(template_file)}: {message}") from None


def _parse_positive_int(template_file: Path, field: str, raw: Any) -> int:
    if raw is None:
        _err(template_file, f"field {field!r} is required and cannot be null")
    if isinstance(raw, bool):
        _err(template_file, f"field {field!r} must be an integer, got boolean")
    if isinstance(raw, str):
        raw_stripped = raw.strip()
        if not raw_stripped:
            _err(template_file, f"field {field!r} must be a non-empty integer string")
        try:
            value = int(raw_stripped, 10)
        except ValueError:
            _err(template_file, f"field {field!r} must be an integer, got {raw!r}")
    elif isinstance(raw, int):
        value = raw
    else:
        _err(template_file, f"field {field!r} must be an integer, got type {type(raw).__name__}")
    if value < 1:
        _err(template_file, f"field {field!r} must be >= 1, got {value}")
    return value


def _parse_os_image(template_file: Path, raw: Any) -> Optional[str]:
    """
    ``os_image`` is reserved for future cloud image / import workflows.

    Accepts absent key, null, empty string, or a non-empty string.
    """
    if raw is None:
        return None
    if raw == "":
        return None
    if isinstance(raw, str):
        s = raw.strip()
        return s if s else None
    _err(
        template_file,
        f"field 'os_image' must be a string or null (future use), got type {type(raw).__name__}",
    )


def _parse_script(template_file: Path, raw: Any) -> Optional[str]:
    if raw is None:
        return None
    if raw == "":
        return None
    if not isinstance(raw, str):
        _err(template_file, f"field 'script' must be a string path, got type {type(raw).__name__}")
    path_str = raw.strip()
    if not path_str:
        _err(template_file, "field 'script' must be a non-empty path when set")
    return path_str


def _resolve_script_path(template_path: Path, script_ref: str) -> Path:
    raw = Path(script_ref).expanduser()
    if raw.is_absolute():
        return raw
    cwd_hit = Path.cwd() / raw
    if cwd_hit.is_file():
        return cwd_hit
    return template_path.parent / raw


def validate_template(data: Mapping[str, Any], *, template_path: Path) -> ValidatedTemplate:
    """
    Validate template mapping and return a :class:`ValidatedTemplate`.

    Args:
        data: Parsed YAML root (must be a mapping).
        template_path: Path to the template file (for error messages and script resolution).

    Raises:
        TemplateValidationError: On unknown fields, missing required keys, bad types, or missing script file.
    """
    if not isinstance(data, Mapping):
        _err(template_path, "root must be a mapping (object)")

    keys = set(data.keys())
    unknown = keys - ALLOWED_FIELDS
    if unknown:
        _err(
            template_path,
            "unknown field(s): {}. Allowed: {}".format(
                ", ".join(sorted(repr(k) for k in unknown)),
                ", ".join(sorted(ALLOWED_FIELDS)),
            ),
        )

    missing = REQUIRED_FIELDS - keys
    if missing:
        _err(
            template_path,
            "missing required field(s): {}. Required: {}".format(
                ", ".join(sorted(repr(m) for m in missing)),
                ", ".join(sorted(REQUIRED_FIELDS)),
            ),
        )

    name_raw = data["name"]
    if not isinstance(name_raw, str) or not name_raw.strip():
        _err(template_path, "field 'name' must be a non-empty string")

    memory = _parse_positive_int(template_path, "memory", data["memory"])
    if memory < 16:
        _err(template_path, f"field 'memory' must be at least 16 (MB) for KVM guests, got {memory}")
    cores = _parse_positive_int(template_path, "cores", data["cores"])
    disk = _parse_positive_int(template_path, "disk", data["disk"])

    os_image: Optional[str]
    if "os_image" in data:
        os_image = _parse_os_image(template_path, data.get("os_image"))
    else:
        os_image = None

    script: Optional[str]
    if "script" in data:
        script = _parse_script(template_path, data.get("script"))
    else:
        script = None

    script_resolved: Optional[Path] = None
    if script is not None:
        script_resolved = _resolve_script_path(template_path, script)
        if not script_resolved.is_file():
            _err(
                template_path,
                f"field 'script' points to missing file {script!r} (resolved to {script_resolved})",
            )

    bridge = data.get("bridge")
    if bridge is not None and not isinstance(bridge, str):
        _err(template_path, f"field 'bridge' must be a string, got type {type(bridge).__name__}")
    bridge = bridge.strip() if isinstance(bridge, str) else None
    if bridge == "":
        bridge = None

    storage = data.get("storage")
    if storage is not None and not isinstance(storage, str):
        _err(template_path, f"field 'storage' must be a string, got type {type(storage).__name__}")
    storage = storage.strip() if isinstance(storage, str) else None
    if storage == "":
        storage = None

    ostype = data.get("ostype")
    if ostype is not None and not isinstance(ostype, str):
        _err(template_path, f"field 'ostype' must be a string, got type {type(ostype).__name__}")
    ostype = ostype.strip() if isinstance(ostype, str) else None
    if ostype == "":
        ostype = None

    vmid: Optional[int] = None
    if "vmid" in data and data["vmid"] is not None:
        vmid = _parse_positive_int(template_path, "vmid", data["vmid"])

    ssh_host = data.get("ssh_host")
    if ssh_host is not None and not isinstance(ssh_host, str):
        _err(template_path, f"field 'ssh_host' must be a string, got type {type(ssh_host).__name__}")
    ssh_host = ssh_host.strip() if isinstance(ssh_host, str) else None
    if ssh_host == "":
        ssh_host = None

    ssh_password = data.get("ssh_password")
    if ssh_password is not None and not isinstance(ssh_password, str):
        _err(
            template_path,
            f"field 'ssh_password' must be a string, got type {type(ssh_password).__name__}",
        )
    ssh_password = ssh_password if isinstance(ssh_password, str) and ssh_password else None

    ci_user = data.get("ci_user")
    if ci_user is not None:
        if not isinstance(ci_user, str) or not ci_user.strip():
            _err(template_path, "field 'ci_user' must be a non-empty string")
        ci_user = ci_user.strip()
    ci_password = data.get("ci_password")
    if ci_password is not None:
        if not isinstance(ci_password, str):
            _err(template_path, f"field 'ci_password' must be a string, got type {type(ci_password).__name__}")
    ci_ssh_keys_raw = data.get("ci_ssh_keys")
    ci_ssh_keys: List[str] = []
    if ci_ssh_keys_raw is not None:
        if isinstance(ci_ssh_keys_raw, str):
            ci_ssh_keys = [ci_ssh_keys_raw.strip()] if ci_ssh_keys_raw.strip() else []
        elif isinstance(ci_ssh_keys_raw, list):
            for i, k in enumerate(ci_ssh_keys_raw):
                if not isinstance(k, str):
                    _err(template_path, f"field 'ci_ssh_keys[{i}]' must be a string")
                if k.strip():
                    ci_ssh_keys.append(k.strip())
        else:
            _err(template_path, f"field 'ci_ssh_keys' must be a string or list, got type {type(ci_ssh_keys_raw).__name__}")
    ci_ip_config = data.get("ci_ip_config")
    if ci_ip_config is not None:
        if not isinstance(ci_ip_config, str):
            _err(template_path, f"field 'ci_ip_config' must be a string, got type {type(ci_ip_config).__name__}")
        ci_ip_config = ci_ip_config.strip() or None
    ci_nameserver = data.get("ci_nameserver")
    if ci_nameserver is not None:
        if not isinstance(ci_nameserver, str):
            _err(template_path, f"field 'ci_nameserver' must be a string, got type {type(ci_nameserver).__name__}")
        ci_nameserver = ci_nameserver.strip() or None
    ci_searchdomain = data.get("ci_searchdomain")
    if ci_searchdomain is not None:
        if not isinstance(ci_searchdomain, str):
            _err(template_path, f"field 'ci_searchdomain' must be a string, got type {type(ci_searchdomain).__name__}")
        ci_searchdomain = ci_searchdomain.strip() or None

    return ValidatedTemplate(
        name=name_raw.strip(),
        memory=memory,
        cores=cores,
        disk=disk,
        os_image=os_image,
        script=script,
        script_resolved_path=script_resolved,
        bridge=bridge,
        storage=storage,
        ostype=ostype,
        vmid=vmid,
        ssh_host=ssh_host,
        ssh_password=ssh_password,
        ci_user=ci_user,
        ci_password=ci_password,
        ci_ssh_keys=ci_ssh_keys,
        ci_ip_config=ci_ip_config,
        ci_nameserver=ci_nameserver,
        ci_searchdomain=ci_searchdomain,
    )
