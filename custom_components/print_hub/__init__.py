"""HA Print Hub: sensors, printing and scanning for 2D network printers (a virtual printer comes later)."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .const import (
    CARD_URL,
    CONF_VERIFY_SSL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    OPTION_VIRTUAL_BIND,
    OPTION_VIRTUAL_PORT,
    VERSION,
)
from .coordinator import PrintHubCoordinator, PrintHubHealthCoordinator
from .services import async_register_services
from .validation import build_client
from .view import PrintHubPrintView
from .virtual_setup import build_virtual_server, settings_changed

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type PrintHubConfigEntry = ConfigEntry[PrintHubCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the services, the upload endpoint and the dashboard card.

    None of them is tied to one config entry.
    """
    async_register_services(hass)
    hass.http.register_view(PrintHubPrintView())
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(Path(__file__).parent / "frontend" / "print-hub-card.js"), cache_headers=False)]
    )
    add_extra_js_url(hass, f"{CARD_URL}?v={VERSION}")  # the version in the URL refreshes the browser cache on updates
    return True


async def async_setup_entry(hass: HomeAssistant, entry: PrintHubConfigEntry) -> bool:
    """Set up a printer from a config entry."""
    session = async_get_clientsession(hass, verify_ssl=entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL))
    coordinator = PrintHubCoordinator(hass, entry, build_client(session, dict(entry.data)))
    # An unreachable printer must not stop the setup: the entities start as unavailable and recover on a later poll,
    # and the virtual printer and the options listener still come up. (Credentials are still checked in the config flow.)
    await coordinator.async_refresh()
    coordinator.health = PrintHubHealthCoordinator(hass, entry, coordinator.client)
    await coordinator.health.async_refresh()  # never raises: a closed port is a normal reading
    entry.runtime_data = coordinator
    coordinator.started_options = dict(entry.options)
    await _async_start_virtual_printer(coordinator, entry)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_start_virtual_printer(coordinator: PrintHubCoordinator, entry: PrintHubConfigEntry) -> None:
    """Start the virtual printer when it is switched on. A failure never breaks the integration."""
    server = build_virtual_server(dict(entry.options), coordinator.client)
    if server is None:
        return
    try:
        await server.start()
    except OSError as err:
        _LOGGER.warning(
            "The virtual printer could not start on %s:%s (%s). Is the address one of this computer's and the port free?",
            entry.options.get(OPTION_VIRTUAL_BIND),
            entry.options.get(OPTION_VIRTUAL_PORT),
            err.strerror or type(err).__name__,
        )
        return
    coordinator.virtual_server = server
    await _async_announce(coordinator, entry)


async def _async_announce(coordinator: PrintHubCoordinator, entry: PrintHubConfigEntry) -> None:
    """Announce the virtual printer over mDNS so phones find it without typing an address. Never fatal."""
    try:
        from zeroconf.asyncio import AsyncServiceInfo

        from homeassistant.components import zeroconf as ha_zeroconf

        from .virtual_advert import advert
        from .virtual_setup import VIRTUAL_PATH

        args = advert(
            entry.title,
            str(entry.options.get(OPTION_VIRTUAL_BIND)),
            int(entry.options.get(OPTION_VIRTUAL_PORT)),
            VIRTUAL_PATH,
            entry.entry_id,
        )
        info = AsyncServiceInfo(**args)
        zc = await ha_zeroconf.async_get_async_instance(coordinator.hass)
        await zc.async_register_service(info, allow_name_change=True)
        coordinator.virtual_advert = (zc, info)
    except Exception as err:  # noqa: BLE001 - announcing is a convenience; printing by address still works
        _LOGGER.warning("The virtual printer could not be announced over mDNS (%s); add it by address instead", type(err).__name__)


async def _async_options_updated(hass: HomeAssistant, entry: PrintHubConfigEntry) -> None:
    """Restart only when a virtual printer setting changed (not for destinations or fingerprints)."""
    if settings_changed(entry.runtime_data.started_options, dict(entry.options)):
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: PrintHubConfigEntry) -> bool:
    """Unload a config entry."""
    announced = getattr(entry.runtime_data, "virtual_advert", None)
    if announced is not None:
        zc, info = announced
        entry.runtime_data.virtual_advert = None
        try:
            await zc.async_unregister_service(info)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not withdraw the mDNS announcement (%s)", type(err).__name__)
    server = entry.runtime_data.virtual_server
    if server is not None:
        await server.stop()
        entry.runtime_data.virtual_server = None
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
