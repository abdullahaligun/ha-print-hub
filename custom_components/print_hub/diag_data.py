"""Builds the diagnostics report people attach to an issue.

The report is built from a list of fields that are safe to share, not by
removing secrets from a copy of the settings. A field that is not on the list
(a new password setting, say) can therefore never leak by accident. Nothing here
holds the printer's address, user names, passwords, keys, destination names,
folders, e-mail addresses, server names, job names or the printer's location.

No Home Assistant imports, so it can be tested.
"""

from __future__ import annotations

from typing import Any

from .const import (
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    OPTION_ADMIN_ONLY,
    OPTION_SCAN_PORT,
    OPTION_SCAN_SSL,
    OPTION_VIRTUAL_BIND,
    OPTION_VIRTUAL_ENABLED,
    OPTION_VIRTUAL_NETWORKS,
    OPTION_VIRTUAL_PORT,
)
from .health import Health
from .model import Job, PrinterInfo

DESTINATIONS_KEY = "destinations"  # same as options_logic.OPTION_KEY, kept here to stay free of the flow code


def _job(job: Job | None) -> dict[str, Any] | None:
    if job is None:
        return None
    return {"job_id": job.job_id, "state": job.state, "reasons": list(job.reasons)}  # the job name can be a file name


def _printer(info: PrinterInfo | None) -> dict[str, Any] | None:
    if info is None:
        return None
    return {
        "model": info.model,
        "firmware": info.firmware,
        "state": info.state,
        "state_reasons": list(info.state_reasons),
        "state_message": info.state_message,
        "accepting_jobs": info.accepting_jobs,
        "queued_jobs": info.queued_jobs,
        "uptime_s": info.uptime_s,
        "pages": info.pages,
        "media_ready": list(info.media_ready),
        "alerts": list(info.alerts),
        "notices": list(info.notices),
        "document_formats": list(info.document_formats),
        "markers": [
            {"name": m.name, "level": m.level, "color": m.color, "kind": m.kind, "low_level": m.low_level}
            for m in info.markers
        ],
        "active_job": _job(info.active_job),
        "last_job": _job(info.last_job),
    }


def _health(health: Health | None) -> dict[str, Any] | None:
    if health is None:
        return None
    return {
        "print_port_open": health.ipp_port_open,
        "web_page_open": health.web_port_open,
        "print_port_connect_ms": health.ipp_connect_ms,
        "web_connect_ms": health.web_connect_ms,
        "ipp_response_ms": health.ipp_response_ms,
    }


def _destinations(options: dict[str, Any]) -> dict[str, Any]:
    saved = options.get(DESTINATIONS_KEY) or {}
    kinds: dict[str, int] = {}
    if isinstance(saved, dict):
        for config in saved.values():
            kind = str(config.get("type", "unknown")) if isinstance(config, dict) else "unknown"
            kinds[kind] = kinds.get(kind, 0) + 1
    return {"count": sum(kinds.values()), "by_type": kinds}


def build_diagnostics(
    version: str,
    data: dict[str, Any],
    options: dict[str, Any],
    info: PrinterInfo | None,
    health: Health | None,
) -> dict[str, Any]:
    """The report. Every value comes from a named field, see the module text."""
    networks = options.get(OPTION_VIRTUAL_NETWORKS) or ""
    return {
        "version": version,
        "connection": {
            "port": data.get(CONF_PORT),
            "tls": data.get(CONF_SSL),
            "verify_tls": data.get(CONF_VERIFY_SSL),
            "uses_credentials": bool(data.get(CONF_USERNAME) or data.get(CONF_PASSWORD)),
        },
        "settings": {
            "print_admin_only": options.get(OPTION_ADMIN_ONLY),
            "scan_port": options.get(OPTION_SCAN_PORT),
            "scan_tls": options.get(OPTION_SCAN_SSL),
        },
        "virtual_printer": {
            "enabled": bool(options.get(OPTION_VIRTUAL_ENABLED)),
            "port": options.get(OPTION_VIRTUAL_PORT),
            "listen_address_set": bool(options.get(OPTION_VIRTUAL_BIND)),
            "network_count": len([n for n in str(networks).replace(",", "\n").splitlines() if n.strip()]),
        },
        "scan_destinations": _destinations(options),
        "printer": _printer(info),
        "connection_health": _health(health),
    }
