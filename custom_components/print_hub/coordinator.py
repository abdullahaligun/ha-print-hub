"""Polls the printer on a schedule and shares the result with the entities."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import PrintHubAuthError, PrintHubClient, PrintHubError
from .const import DOMAIN
from .model import PrinterInfo

_LOGGER = logging.getLogger(__name__)

SCAN_INTERVAL = timedelta(seconds=60)


class PrintHubCoordinator(DataUpdateCoordinator[PrinterInfo]):
    """One coordinator per configured printer."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: PrintHubClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        self.virtual_server = None  # the virtual printer's server, when it is switched on and running
        self.started_options: dict = {}  # the options this entry was set up with, to spot a change that needs a restart

    async def _async_update_data(self) -> PrinterInfo:
        try:
            return await self.client.get_printer()
        except PrintHubAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except PrintHubError as err:
            raise UpdateFailed(f"Printer did not answer: {err}") from err
