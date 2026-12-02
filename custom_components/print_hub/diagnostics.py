"""Diagnostics download for a printer (Settings, Devices & services, the printer, Download diagnostics)."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import VERSION
from .diag_data import build_diagnostics


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Return a report that is safe to attach to an issue: see diag_data.py for what it holds."""
    coordinator = entry.runtime_data
    health = coordinator.health.data if coordinator.health is not None else None
    return build_diagnostics(VERSION, dict(entry.data), dict(entry.options), coordinator.data, health)
