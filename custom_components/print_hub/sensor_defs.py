"""Plain descriptions of the entities Print Hub creates, and how to read their values.

Kept free of Home Assistant imports so the value logic can be unit tested. The
platform files turn these descriptions into real entities.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .model import PrinterInfo


@dataclass(frozen=True)
class SensorDef:
    """One sensor: a key, how to get its value, and display hints (as plain strings)."""

    key: str
    value: Callable[[Any], Any]  # takes a PrinterInfo, or a Health reading for the health sensors
    unit: str | None = None
    device_class: str | None = None
    state_class: str | None = None
    category: str | None = None  # "diagnostic" or None
    icon: str | None = None
    options: tuple[str, ...] | None = None  # for enum sensors
    optional: bool = False  # only created once the printer reports a value
    attributes: Callable[[Any], dict[str, Any]] | None = None  # extra state attributes


@dataclass(frozen=True)
class BinaryDef:
    """One binary sensor."""

    key: str
    value: Callable[[Any], bool | None]
    device_class: str | None = None
    category: str | None = None
    icon: str | None = None


STATES = ("idle", "processing", "stopped", "unknown")


def _state(info: PrinterInfo) -> str:
    return info.state if info.state in STATES else "unknown"


def _reasons(info: PrinterInfo) -> str | None:
    return ", ".join(info.state_reasons) if info.state_reasons else None


def _message(info: PrinterInfo) -> str | None:
    return info.state_message or None


def _media(info: PrinterInfo) -> str | None:
    return ", ".join(info.media_ready) if info.media_ready else None


def _job_label(job: Any) -> str | None:
    """Text for a job sensor: the job name, or its number when it has none. Home Assistant states hold 255 characters."""
    if job is None:
        return None
    text = job.name or (f"#{job.job_id}" if job.job_id is not None else None)
    return text[:255] if text else None


def _job_attributes(job: Any) -> dict[str, Any]:
    if job is None:
        return {}
    return {"job_id": job.job_id, "job_name": (job.name or "")[:255] or None, "job_state": job.state, "reasons": list(job.reasons)}


def _active_job(info: PrinterInfo) -> str | None:
    return _job_label(info.active_job)


def _last_job(info: PrinterInfo) -> str | None:
    return info.last_job.state if info.last_job else None


PROBLEM_CAUSES = ("none", "paper_empty", "paper_jam", "ink_empty", "ink_low", "cover_open", "offline", "other")

# Matched in order against the printer's problem texts with everything but letters and digits removed,
# so "media-empty-warning", "trayEmpty" and "Tray Empty" all look the same.
_CAUSE_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("paper_jam", ("jam",)),
    ("paper_empty", ("trayempty", "mediaempty", "medianeeded", "outofpaper", "nopaper")),
    ("ink_empty", ("supplyempty", "tonerempty", "inkempty", "outofink", "outoftoner")),
    ("ink_low", ("supplylow", "tonerlow", "inklow", "lowink", "lowtoner")),
    ("cover_open", ("dooropen", "coveropen")),
    ("offline", ("offline", "shutdown")),
)


def problem_texts(info: PrinterInfo) -> tuple[str, ...]:
    """What the printer itself says is wrong: its alerts and the warning or error state reasons."""
    reasons = tuple(
        r for r in info.state_reasons if r.endswith(("-error", "-warning")) and not r.startswith("none")
    )
    return (*info.alerts, *reasons)


def problem_cause(info: PrinterInfo) -> str:
    """One of PROBLEM_CAUSES: "none" without a problem, "other" when the text is not a known one."""
    texts = problem_texts(info)
    if not texts:
        return "none"
    for cause, patterns in _CAUSE_PATTERNS:
        for text in texts:
            squashed = re.sub(r"[^a-z0-9]", "", text.lower())
            if any(p in squashed for p in patterns):
                return cause
    return "other"


def _problem_attributes(info: PrinterInfo) -> dict[str, Any]:
    texts = problem_texts(info)
    return {"details": [t[:255] for t in texts]} if texts else {}


SENSORS: tuple[SensorDef, ...] = (
    SensorDef("state", _state, device_class="enum", options=STATES, icon="mdi:printer"),
    SensorDef(
        "problem_cause",
        problem_cause,
        device_class="enum",
        options=PROBLEM_CAUSES,
        icon="mdi:alert-circle-outline",
        attributes=_problem_attributes,
    ),
    SensorDef("state_reasons", _reasons, category="diagnostic", icon="mdi:information-outline"),
    SensorDef("state_message", _message, category="diagnostic", icon="mdi:message-text-outline"),
    SensorDef("queued_jobs", lambda i: i.queued_jobs, state_class="measurement", icon="mdi:format-list-numbered"),
    SensorDef(
        "active_job",
        _active_job,
        icon="mdi:printer-outline",
        attributes=lambda i: _job_attributes(i.active_job),
    ),
    SensorDef(
        "last_job",
        _last_job,
        icon="mdi:history",
        attributes=lambda i: _job_attributes(i.last_job),
        optional=True,  # only when the printer lists finished jobs
    ),
    SensorDef("alerts", lambda i: len(i.alerts), state_class="measurement", icon="mdi:alert-outline"),
    SensorDef("uptime", lambda i: i.uptime_s, unit="s", device_class="duration", state_class="measurement", category="diagnostic"),
    SensorDef(
        "pages",
        lambda i: i.pages,
        state_class="total_increasing",
        icon="mdi:file-document-multiple-outline",
        optional=True,  # many printers (for example HP Smart Tank) never report a page count
    ),
    SensorDef("media_ready", _media, category="diagnostic", icon="mdi:file-outline"),
    SensorDef("firmware", lambda i: i.firmware, category="diagnostic", icon="mdi:chip"),
)

BINARY_SENSORS: tuple[BinaryDef, ...] = (
    BinaryDef("accepting_jobs", lambda i: i.accepting_jobs, icon="mdi:tray-arrow-down"),
    BinaryDef("problem", lambda i: i.has_problem, device_class="problem"),
)


# Connection health. These read a Health reading, not a PrinterInfo, and stay
# available when the printer's print service does not answer.
HEALTH_SENSORS: tuple[SensorDef, ...] = (
    SensorDef(
        "ipp_connect_time",
        lambda h: h.ipp_connect_ms,
        unit="ms",
        device_class="duration",
        state_class="measurement",
        category="diagnostic",
        icon="mdi:timer-outline",
    ),
    SensorDef(
        "ipp_response_time",
        lambda h: h.ipp_response_ms,
        unit="ms",
        device_class="duration",
        state_class="measurement",
        category="diagnostic",
        icon="mdi:timer-sand",
    ),
)

HEALTH_BINARY_SENSORS: tuple[BinaryDef, ...] = (
    BinaryDef("ipp_port", lambda h: h.ipp_port_open, device_class="connectivity", category="diagnostic", icon="mdi:printer-check"),
    BinaryDef("web_port", lambda h: h.web_port_open, device_class="connectivity", category="diagnostic", icon="mdi:web"),
)


def marker_key(index: int) -> str:
    """Entity key of the ink sensor with this marker index."""
    return f"ink_{index}"


def marker_value(info: PrinterInfo, index: int) -> int | None:
    """Ink level in percent, or None when the printer does not report it."""
    return info.markers[index].level if 0 <= index < len(info.markers) else None


INK_COLORS = ("cyan", "magenta", "yellow", "black")


def marker_color_key(info: PrinterInfo, index: int) -> str | None:
    """cyan, magenta, yellow or black when the tank is one of those, else None.

    Lets the sensor name come from the translation files instead of whatever
    English text the printer sends.
    """
    if not 0 <= index < len(info.markers):
        return None
    marker = info.markers[index]
    text = f"{marker.name} {marker.color or ''}".lower()
    for color in INK_COLORS:
        if re.search(rf"\b{color}\b", text):
            return color
    return None


def marker_name(info: PrinterInfo, index: int) -> str:
    """Display name of an ink sensor, from what the printer calls the tank."""
    if 0 <= index < len(info.markers):
        return info.markers[index].name
    return f"Ink {index + 1}"
