"""Saved scan destinations: what is stored, how it is checked, how it becomes a Delivery.

A destination is a plain dict kept in the config entry's options under a short name,
for example "Home mail" or "NAS". No Home Assistant imports, so it can be tested.
Secrets (passwords, private keys) live in these dicts; `redact` removes them for
diagnostics and logs.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from .ftp_upload import SECURITY as FTP_SECURITY
from .ftp_upload import FtpSettings
from .mailer import MAX_RECIPIENTS, SECURITY as MAIL_SECURITY
from .mailer import SmtpSettings, valid_address
from .scan_flow import Delivery, email_delivery, folder_delivery, ftp_delivery, sftp_delivery
from .secret_refs import SECRET_FIELDS, has_references, is_reference, resolve_config
from .sftp_upload import SftpSettings

DESTINATION_TYPES = ("folder", "email", "ftp", "sftp")
DEFAULT_PORTS = {"email": 587, "ftp": 21, "sftp": 22}
_NAME = re.compile(r"^[A-Za-z0-9 _-]{1,40}$")


def valid_destination_name(name: str) -> bool:
    return bool(_NAME.match(name or "")) and name == name.strip()


def _port(config: dict[str, Any], kind: str) -> int | None:
    try:
        value = int(config.get("port", DEFAULT_PORTS[kind]))
    except (TypeError, ValueError):
        return None
    return value if 1 <= value <= 65535 else None


def _recipients(value: Any) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[,\s;]+", value)
    return [v.strip() for v in (value or []) if v and v.strip()]


def validate_destination(config: dict[str, Any]) -> dict[str, str]:
    """Return {field: error_key} for everything wrong; empty means the destination is fine."""
    errors: dict[str, str] = {}
    kind = config.get("type")
    if kind not in DESTINATION_TYPES:
        return {"type": "invalid_type"}

    if kind == "folder":
        if not str(config.get("folder", "")).strip():
            errors["folder"] = "required"
        return errors

    if not str(config.get("host", "")).strip():
        errors["host"] = "required"
    if _port(config, kind) is None:
        errors["port"] = "invalid_port"

    if kind == "email":
        if config.get("security", "starttls") not in MAIL_SECURITY:
            errors["security"] = "invalid_security"
        if not valid_address(str(config.get("sender", ""))):
            errors["sender"] = "invalid_address"
        recipients = _recipients(config.get("recipients"))
        if not recipients:
            errors["recipients"] = "required"
        elif len(recipients) > MAX_RECIPIENTS or not all(valid_address(r) for r in recipients):
            errors["recipients"] = "invalid_address"
    elif kind == "ftp":
        security = config.get("security", "ftps")
        if security not in FTP_SECURITY:
            errors["security"] = "invalid_security"
        elif security == "none" and not config.get("allow_insecure"):
            errors["security"] = "insecure_not_allowed"
    elif kind == "sftp":
        if not str(config.get("username", "")).strip():
            errors["username"] = "required"
        if not config.get("password") and not config.get("private_key"):
            errors["password"] = "password_or_key_required"
    return errors


def build_delivery(
    config: dict[str, Any],
    is_allowed: Callable[[str], bool],
    on_fingerprint: Callable[[str], None] | None = None,
) -> Delivery:
    """Turn a stored destination into something run_scan can deliver to.

    Secret fields may be `file:` references. They are read only when the scan is sent
    (inside the blocking `run`), so the secret is never held longer than needed.
    """
    errors = validate_destination(config)
    if errors:
        raise ValueError("invalid destination: " + ", ".join(f"{k} ({v})" for k, v in errors.items()))
    if not has_references(config):
        return _build(config, is_allowed, on_fingerprint)

    def run(pages: list[bytes], extension: str, now: datetime) -> str:
        resolved = resolve_config(config, is_allowed)
        return _build(resolved, is_allowed, on_fingerprint).run(pages, extension, now)

    return Delivery(config["type"], run)


def _build(
    config: dict[str, Any],
    is_allowed: Callable[[str], bool],
    on_fingerprint: Callable[[str], None] | None,
) -> Delivery:
    kind = config["type"]
    name = config.get("name") or None

    if kind == "folder":
        return folder_delivery(str(config["folder"]).strip(), is_allowed, name)

    host = str(config["host"]).strip()
    port = _port(config, kind)
    assert port is not None  # validated above

    if kind == "email":
        settings = SmtpSettings(
            host=host,
            port=port,
            security=config.get("security", "starttls"),
            username=config.get("username") or None,
            password=config.get("password") or None,
            sender=str(config["sender"]).strip(),
            verify_tls=bool(config.get("verify_tls", True)),
        )
        return email_delivery(settings, _recipients(config.get("recipients")), config.get("subject") or "Scan", config.get("body") or "")

    if kind == "ftp":
        ftp = FtpSettings(
            host=host,
            port=port,
            security=config.get("security", "ftps"),
            username=config.get("username") or "anonymous",
            password=config.get("password") or "",
            directory=config.get("directory") or "",
            verify_tls=bool(config.get("verify_tls", True)),
            allow_insecure=bool(config.get("allow_insecure", False)),
        )
        return ftp_delivery(ftp, name)

    sftp = SftpSettings(
        host=host,
        port=port,
        username=str(config["username"]).strip(),
        password=config.get("password") or None,
        private_key=config.get("private_key") or None,
        key_passphrase=config.get("key_passphrase") or None,
        directory=config.get("directory") or "",
        host_key_fingerprint=config.get("host_key_fingerprint") or None,
        trust_on_first_use=bool(config.get("trust_on_first_use", False)),
    )
    return sftp_delivery(sftp, name, on_fingerprint)


def redact(config: dict[str, Any]) -> dict[str, Any]:
    """A copy that is safe to show or log: secrets replaced by '***'.

    A `file:` reference is only a path, not a secret, so it stays visible: that helps
    people find a wrong path.
    """
    return {k: ("***" if k in SECRET_FIELDS and v and not is_reference(v) else v) for k, v in config.items()}
