"""Base class shared by all Print Hub entities."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PrintHubCoordinator


class PrintHubEntity(CoordinatorEntity[PrintHubCoordinator]):
    """An entity that belongs to one printer device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: PrintHubCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        info = coordinator.data
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=None,
            model=info.model if info else None,
            sw_version=info.firmware if info else None,
        )
