"""Buttons: one "Scan to <destination>" button for every saved scan destination."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import PrintHubCoordinator
from .entity import PrintHubEntity
from .options_logic import get_destinations


def scan_button_key(destination: str) -> str:
    """Key of the button for one destination; the destination's name makes it unique."""
    return f"scan_to_{destination}"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    """Create a button for each saved destination, and follow the list when it changes."""
    coordinator: PrintHubCoordinator = entry.runtime_data
    known: set[str] = set()

    def _sync() -> None:
        saved = set(get_destinations(dict(entry.options)))
        new = sorted(saved - known)
        if new:
            known.update(new)
            async_add_entities(PrintHubScanButton(coordinator, name) for name in new)
        gone = known - saved
        if gone:
            registry = er.async_get(hass)
            for name in gone:
                entity_id = registry.async_get_entity_id("button", DOMAIN, f"{entry.entry_id}_{scan_button_key(name)}")
                if entity_id:
                    registry.async_remove(entity_id)
            known.difference_update(gone)

    async def _options_updated(hass: HomeAssistant, updated: ConfigEntry) -> None:
        _sync()

    _sync()
    entry.async_on_unload(entry.add_update_listener(_options_updated))


class PrintHubScanButton(PrintHubEntity, ButtonEntity):
    """Scans one page from the flatbed with the default settings and sends it to one destination."""

    _attr_translation_key = "scan_to"
    _attr_icon = "mdi:scanner"

    def __init__(self, coordinator: PrintHubCoordinator, destination: str) -> None:
        super().__init__(coordinator, scan_button_key(destination))
        self._destination = destination
        self._attr_translation_placeholders = {"destination": destination}

    async def async_press(self) -> None:
        """Runs the same service as an automation would, so every check and message is shared."""
        entry = self.coordinator.config_entry
        device = dr.async_get(self.hass).async_get_device(identifiers={(DOMAIN, entry.entry_id)})
        data: dict = {"destinations": [self._destination]}
        if device is not None:
            data["device_id"] = [device.id]
        await self.hass.services.async_call(DOMAIN, "scan", data, blocking=True)
