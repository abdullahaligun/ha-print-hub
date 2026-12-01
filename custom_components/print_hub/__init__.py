"""HA Print Hub: sensors, printing and scanning for 2D network printers (a virtual printer comes later)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .const import CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL, DOMAIN
from .coordinator import PrintHubCoordinator
from .services import async_register_services
from .validation import build_client
from .view import PrintHubPrintView

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type PrintHubConfigEntry = ConfigEntry[PrintHubCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the services and the upload endpoint; they are not tied to one config entry."""
    async_register_services(hass)
    hass.http.register_view(PrintHubPrintView())
    return True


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
