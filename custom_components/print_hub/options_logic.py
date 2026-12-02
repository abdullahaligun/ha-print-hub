"""The rules behind the options screen: which fields each destination has, and how
destinations are added, changed and removed. No Home Assistant imports.

Destinations are kept as {name: config} in the config entry's options.
"""

from __future__ import annotations

from typing import Any

from .const import DEFAULT_SCAN_PORT, OPTION_ADMIN_ONLY, OPTION_SCAN_PORT, OPTION_SCAN_SSL
from .destination_config import DEFAULT_PORTS, valid_destination_name, validate_destination
from .secret_refs import SECRET_FIELDS

OPTION_KEY = "destinations"

# (field, kind, required, default). kinds: str, int, bool, secret, text; select:<a|b|c>
FIELD_SPECS: dict[str, list[tuple[str, str, bool, Any]]] = {
    "folder": [
        ("folder", "str", True, ""),
        ("name", "str", False, ""),
    ],
    "email": [
        ("host", "str", True, ""),
        ("port", "int", True, DEFAULT_PORTS["email"]),
        ("security", "select:starttls|ssl|none", True, "starttls"),
        ("verify_tls", "bool", False, True),
        ("username", "str", False, ""),
        ("password", "secret", False, ""),
        ("sender", "str", True, ""),
        ("recipients", "str", True, ""),
        ("subject", "str", False, "Scan"),
    ],
    "ftp": [
        ("host", "str", True, ""),
        ("port", "int", True, DEFAULT_PORTS["ftp"]),
        ("security", "select:ftps|none", True, "ftps"),
        ("allow_insecure", "bool", False, False),
        ("verify_tls", "bool", False, True),
        ("username", "str", False, ""),
        ("password", "secret", False, ""),
        ("directory", "str", False, ""),
        ("name", "str", False, ""),
    ],
    "sftp": [
        ("host", "str", True, ""),
        ("port", "int", True, DEFAULT_PORTS["sftp"]),
        ("username", "str", True, ""),
        ("password", "secret", False, ""),
        ("private_key", "secret", False, ""),
        ("key_passphrase", "secret", False, ""),
        ("directory", "str", False, ""),
        ("host_key_fingerprint", "str", False, ""),
        ("trust_on_first_use", "bool", False, False),
        ("name", "str", False, ""),
    ],
}


def select_options(kind: str) -> list[str]:
    """The choices of a `select:a|b` field kind."""
    return kind.split(":", 1)[1].split("|") if kind.startswith("select:") else []


def all_field_names() -> list[str]:
    """Every field name any destination type uses (for the translations)."""
    seen: list[str] = []
    for specs in FIELD_SPECS.values():
        for field, *_ in specs:
            if field not in seen:
                seen.append(field)
    return seen


SETTINGS_DEFAULTS: dict[str, Any] = {
    OPTION_ADMIN_ONLY: False,
    OPTION_SCAN_PORT: DEFAULT_SCAN_PORT,
    OPTION_SCAN_SSL: True,
}


def settings_values(options: dict[str, Any]) -> dict[str, Any]:
    """The printer-wide settings, with defaults for anything not saved yet."""
    return {key: options.get(key, default) for key, default in SETTINGS_DEFAULTS.items()}


def prepare_settings(submitted: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Check the settings form. Returns the values to save and the errors (field -> key)."""
    errors: dict[str, str] = {}
    try:
        port = int(submitted.get(OPTION_SCAN_PORT, DEFAULT_SCAN_PORT))
    except (TypeError, ValueError):
        port = 0
    if not 1 <= port <= 65535:
        errors[OPTION_SCAN_PORT] = "invalid_port"
    values = {
        OPTION_ADMIN_ONLY: bool(submitted.get(OPTION_ADMIN_ONLY, False)),
        OPTION_SCAN_PORT: port,
        OPTION_SCAN_SSL: bool(submitted.get(OPTION_SCAN_SSL, True)),
    }
    return values, errors


def get_destinations(options: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The saved destinations (a copy, so callers can change it freely)."""
    return {name: dict(config) for name, config in (options.get(OPTION_KEY) or {}).items()}


def form_defaults(config: dict[str, Any]) -> dict[str, Any]:
    """Values to pre-fill an edit form: everything except secrets, which stay blank."""
    return {k: v for k, v in config.items() if k not in SECRET_FIELDS or str(v).startswith("file:")}


def _clean(kind: str, submitted: dict[str, Any]) -> dict[str, Any]:
    """Keep only the fields of this type, drop blanks, trim text."""
    allowed = {field for field, *_ in FIELD_SPECS[kind]}
    config: dict[str, Any] = {"type": kind}
    for key, value in submitted.items():
        if key not in allowed:
            continue
        if isinstance(value, str):
            value = value.strip() if key not in SECRET_FIELDS else value.strip("\r\n")
            if value == "":
                continue
        config[key] = value
    return config


def prepare(kind: str, submitted: dict[str, Any], existing: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, str]]:
    """Turn a submitted form into a destination, and the errors to show (field -> error key).

    When editing, a secret left blank keeps its old value.
    """
    if kind not in FIELD_SPECS:
        return {}, {"base": "invalid_type"}
    config = _clean(kind, submitted)
    if existing:
        for field in SECRET_FIELDS:
            if field not in config and existing.get(field):
                config[field] = existing[field]
    return config, validate_destination(config)


def add_destination(destinations: dict[str, dict[str, Any]], name: str, config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """A new list with the destination added. Raises ValueError with an error key."""
    name = (name or "").strip()
    if not valid_destination_name(name):
        raise ValueError("name_invalid")
    if name in destinations:
        raise ValueError("name_exists")
    updated = {k: dict(v) for k, v in destinations.items()}
    updated[name] = config
    return updated


def update_destination(destinations: dict[str, dict[str, Any]], name: str, config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if name not in destinations:
        raise ValueError("not_found")
    updated = {k: dict(v) for k, v in destinations.items()}
    updated[name] = config
    return updated


def remove_destination(destinations: dict[str, dict[str, Any]], name: str) -> dict[str, dict[str, Any]]:
    if name not in destinations:
        raise ValueError("not_found")
    return {k: dict(v) for k, v in destinations.items() if k != name}


def with_fingerprint(destinations: dict[str, dict[str, Any]], name: str, fingerprint: str) -> dict[str, dict[str, Any]] | None:
    """Pin an SFTP server's fingerprint the first time it is seen.

    Returns the updated destinations, or None when nothing should change: the
    destination is gone, is not SFTP, or already has a fingerprint (a changed key is
    refused by the upload itself; it is never overwritten here).
    """
    config = destinations.get(name)
    if not config or config.get("type") != "sftp" or config.get("host_key_fingerprint") or not fingerprint:
        return None
    updated = {k: dict(v) for k, v in destinations.items()}
    updated[name]["host_key_fingerprint"] = fingerprint
    updated[name]["trust_on_first_use"] = False  # from now on the pinned key is what counts
    return updated


def summary(name: str, config: dict[str, Any]) -> str:
    """One line for a list: what it is and where it goes. Never contains a secret."""
    kind = config.get("type", "?")
    if kind == "folder":
        where = config.get("folder", "")
    elif kind == "email":
        where = str(config.get("recipients", "")).replace("\n", " ")
    else:
        where = f"{config.get('host', '')}:{config.get('port', DEFAULT_PORTS.get(kind, ''))}"
    return f"{name} ({kind} → {where})"
