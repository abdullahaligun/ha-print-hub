"""Base classes shared by all Print Hub entities."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PrintHubCoordinator, PrintHubHealthCoordinator
from .model import PrinterInfo


def _device_info(entry: ConfigEntry, info: PrinterInfo | None) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer=None,
        model=info.model if info else None,
        sw_version=info.firmware if info else None,
    )


class PrintHubEntity(CoordinatorEntity[PrintHubCoordinator]):
    """An entity that belongs to one printer device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: PrintHubCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = _device_info(entry, coordinator.data)


class PrintHubHealthEntity(CoordinatorEntity[PrintHubHealthCoordinator]):
    """A connection health entity of the same printer device.

    It follows the health coordinator, so it keeps working while the printer's
    print service does not answer and the other entities are unavailable.
    """

    _attr_has_entity_name = True

    def __init__(self, health: PrintHubHealthCoordinator, printer: PrintHubCoordinator, key: str) -> None:
        super().__init__(health)
        entry = health.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = _device_info(entry, printer.data)
