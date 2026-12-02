"""Sensors: printer state, queue, ink levels and more."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import PrintHubCoordinator, PrintHubHealthCoordinator
from .entity import PrintHubEntity, PrintHubHealthEntity
from .sensor_defs import HEALTH_SENSORS, SENSORS, SensorDef, marker_color_key, marker_key, marker_name, marker_value


def _description(d: SensorDef) -> SensorEntityDescription:
    return SensorEntityDescription(
        key=d.key,
        translation_key=d.key,
        native_unit_of_measurement=d.unit,
        device_class=SensorDeviceClass(d.device_class) if d.device_class else None,
        state_class=SensorStateClass(d.state_class) if d.state_class else None,
        entity_category=EntityCategory(d.category) if d.category else None,
        icon=d.icon,
        options=list(d.options) if d.options else None,
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    """Create the sensors, and an ink sensor for every tank the printer reports."""
    coordinator: PrintHubCoordinator = entry.runtime_data
    known_optional: set[str] = set()
    known_markers: set[int] = set()

    def _add_new() -> None:
        data = coordinator.data
        new_sensors = [
            d
            for d in SENSORS
            if d.key not in known_optional and (not d.optional or (data is not None and d.value(data) is not None))
        ]
        known_optional.update(d.key for d in new_sensors)
        if new_sensors:
            async_add_entities(PrintHubSensor(coordinator, d) for d in new_sensors)

        count = len(data.markers) if data else 0
        new = [i for i in range(count) if i not in known_markers]
        if new:
            known_markers.update(new)
            async_add_entities(PrintHubInkSensor(coordinator, i) for i in new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))

    if coordinator.health is not None:
        async_add_entities(PrintHubHealthSensor(coordinator.health, coordinator, d) for d in HEALTH_SENSORS)


class PrintHubSensor(PrintHubEntity, SensorEntity):
    """A sensor described by a SensorDef."""

    def __init__(self, coordinator: PrintHubCoordinator, definition: SensorDef) -> None:
        super().__init__(coordinator, definition.key)
        self._definition = definition
        self.entity_description = _description(definition)

    @property
    def native_value(self):  # noqa: ANN201 - value type depends on the sensor
        return self._definition.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict | None:
        attributes = self._definition.attributes
        return attributes(self.coordinator.data) if attributes else None


class PrintHubHealthSensor(PrintHubHealthEntity, SensorEntity):
    """A connection health reading (times in milliseconds)."""

    def __init__(self, health: PrintHubHealthCoordinator, printer: PrintHubCoordinator, definition: SensorDef) -> None:
        super().__init__(health, printer, definition.key)
        self._definition = definition
        self.entity_description = _description(definition)

    @property
    def native_value(self):  # noqa: ANN201 - value type depends on the sensor
        return self._definition.value(self.coordinator.data)


class PrintHubInkSensor(PrintHubEntity, SensorEntity):
    """Ink level of one tank or cartridge, in percent."""

    _attr_native_unit_of_measurement = "%"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:water-percent"

    def __init__(self, coordinator: PrintHubCoordinator, index: int) -> None:
        super().__init__(coordinator, marker_key(index))
        self._index = index
        color = marker_color_key(coordinator.data, index)
        if color:
            self._attr_translation_key = f"ink_{color}"  # a translated name, see strings.json
        else:
            self._attr_name = marker_name(coordinator.data, index)

    @property
    def native_value(self) -> int | None:
        return marker_value(self.coordinator.data, self._index)
