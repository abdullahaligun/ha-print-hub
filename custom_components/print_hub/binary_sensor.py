"""Binary sensors: is the printer accepting jobs, does it report a problem."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import PrintHubCoordinator, PrintHubHealthCoordinator
from .entity import PrintHubEntity, PrintHubHealthEntity
from .sensor_defs import BINARY_SENSORS, HEALTH_BINARY_SENSORS, BinaryDef


def _description(d: BinaryDef) -> BinarySensorEntityDescription:
    return BinarySensorEntityDescription(
        key=d.key,
        translation_key=d.key,
        device_class=BinarySensorDeviceClass(d.device_class) if d.device_class else None,
        entity_category=EntityCategory(d.category) if d.category else None,
        icon=d.icon,
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    """Create the binary sensors."""
    coordinator: PrintHubCoordinator = entry.runtime_data
    async_add_entities(PrintHubBinarySensor(coordinator, d) for d in BINARY_SENSORS)
    if coordinator.health is not None:
        async_add_entities(PrintHubHealthBinarySensor(coordinator.health, coordinator, d) for d in HEALTH_BINARY_SENSORS)


class PrintHubHealthBinarySensor(PrintHubHealthEntity, BinarySensorEntity):
    """Is a port of the printer reachable. Stays available when the print service hangs."""

    def __init__(self, health: PrintHubHealthCoordinator, printer: PrintHubCoordinator, definition: BinaryDef) -> None:
        super().__init__(health, printer, definition.key)
        self._definition = definition
        self.entity_description = _description(definition)

    @property
    def is_on(self) -> bool | None:
        return self._definition.value(self.coordinator.data)


class PrintHubBinarySensor(PrintHubEntity, BinarySensorEntity):
    """A binary sensor described by a BinaryDef."""

    def __init__(self, coordinator: PrintHubCoordinator, definition: BinaryDef) -> None:
        super().__init__(coordinator, definition.key)
        self._definition = definition
        self.entity_description = _description(definition)

    @property
    def is_on(self) -> bool | None:
        return self._definition.value(self.coordinator.data)
