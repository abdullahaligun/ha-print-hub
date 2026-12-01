"""Plain descriptions of the entities Print Hub creates, and how to read their values.

Kept free of Home Assistant imports so the value logic can be unit tested. The
platform files turn these descriptions into real entities.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .model import PrinterInfo


@dataclass(frozen=True)
class SensorDef:
    """One sensor: a key, how to get its value, and display hints (as plain strings)."""

    key: str
    value: Callable[[PrinterInfo], Any]
    unit: str | None = None
    device_class: str | None = None
    state_class: str | None = None
    category: str | None = None  # "diagnostic" or None
    icon: str | None = None
    options: tuple[str, ...] | None = None  # for enum sensors


@dataclass(frozen=True)
class BinaryDef:
    """One binary sensor."""

    key: str
    value: Callable[[PrinterInfo], bool | None]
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


SENSORS: tuple[SensorDef, ...] = (
    SensorDef("state", _state, device_class="enum", options=STATES, icon="mdi:printer"),
    SensorDef("state_reasons", _reasons, category="diagnostic", icon="mdi:information-outline"),
    SensorDef("state_message", _message, category="diagnostic", icon="mdi:message-text-outline"),
    SensorDef("queued_jobs", lambda i: i.queued_jobs, state_class="measurement", icon="mdi:format-list-numbered"),
    SensorDef("alerts", lambda i: len(i.alerts), state_class="measurement", icon="mdi:alert-outline"),
    SensorDef("uptime", lambda i: i.uptime_s, unit="s", device_class="duration", state_class="measurement", category="diagnostic"),
    SensorDef("pages", lambda i: i.pages, state_class="total_increasing", icon="mdi:file-document-multiple-outline"),
    SensorDef("media_ready", _media, category="diagnostic", icon="mdi:file-outline"),
    SensorDef("firmware", lambda i: i.firmware, category="diagnostic", icon="mdi:chip"),
)

BINARY_SENSORS: tuple[BinaryDef, ...] = (
    BinaryDef("accepting_jobs", lambda i: i.accepting_jobs, icon="mdi:tray-arrow-down"),
    BinaryDef("problem", lambda i: i.has_problem, device_class="problem"),
)


def marker_key(index: int) -> str:
    """Entity key of the ink sensor with this marker index."""
    return f"ink_{index}"


def marker_value(info: PrinterInfo, index: int) -> int | None:
    """Ink level in percent, or None when the printer does not report it."""
    return info.markers[index].level if 0 <= index < len(info.markers) else None


def marker_name(info: PrinterInfo, index: int) -> str:
    """Display name of an ink sensor, from what the printer calls the tank."""
    if 0 <= index < len(info.markers):
        return info.markers[index].name
    return f"Ink {index + 1}"
