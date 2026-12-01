"""HA Print Hub: sensors for 2D network printers (printing, scanning and a virtual printer come later)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL
from .coordinator import PrintHubCoordinator
from .validation import build_client

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]

type PrintHubConfigEntry = ConfigEntry[PrintHubCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: PrintHubConfigEntry) -> bool:
    """Set up a printer from a config entry."""
    session = async_get_clientsession(hass, verify_ssl=entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL))
    coordinator = PrintHubCoordinator(hass, entry, build_client(session, dict(entry.data)))
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: PrintHubConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
