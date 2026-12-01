"""The print_hub.print_file service."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr

from .client import PrintHubError
from .const import DOMAIN
from .files import read_document
from .print_flow import PrintFileError, print_bytes
from .printing import COLOR_MODES, ORIENTATIONS, SIDES

SERVICE_PRINT_FILE = "print_file"

PRINT_FILE_SCHEMA = vol.Schema(
    {
        vol.Optional("device_id"): vol.All(cv.ensure_list, [cv.string]),
        vol.Required("file"): cv.string,
        vol.Optional("copies", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=99)),
        vol.Optional("color_mode"): vol.In(COLOR_MODES),
        vol.Optional("sides"): vol.In(SIDES),
        vol.Optional("orientation"): vol.In(tuple(ORIENTATIONS)),
        vol.Optional("job_name", default="Print Hub"): cv.string,
    }
)


def _target_entries(hass: HomeAssistant, call: ServiceCall) -> list[ConfigEntry]:
    """The loaded printers this call is aimed at. With no target, the only printer."""
    loaded = [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]
    device_ids: list[str] = call.data.get("device_id", [])
    if not device_ids:
        if len(loaded) == 1:
            return loaded
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="several_printers" if loaded else "no_printer")

    registry = dr.async_get(hass)
    wanted: list[ConfigEntry] = []
    for device_id in device_ids:
        device = registry.async_get(device_id)
        if device is None:
            continue
        wanted += [e for e in loaded if e.entry_id in device.config_entries and e not in wanted]
    if not wanted:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_printer")
    return wanted


async def _print_file(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    entries = _target_entries(hass, call)
    try:
        data = await hass.async_add_executor_job(read_document, call.data["file"], hass.config.is_allowed_path)
    except PrintFileError as err:
        raise ServiceValidationError(str(err)) from err

    results: list[dict[str, Any]] = []
    for entry in entries:
        coordinator = entry.runtime_data
        try:
            jobs = await print_bytes(
                coordinator.client,
                data,
                coordinator.data.document_formats,
                hass.async_add_executor_job,
                job_name=call.data["job_name"],
                copies=call.data["copies"],
                color_mode=call.data.get("color_mode"),
                sides=call.data.get("sides"),
                orientation=call.data.get("orientation"),
            )
        except PrintFileError as err:
            raise ServiceValidationError(str(err)) from err
        except PrintHubError as err:
            raise HomeAssistantError(f"The printer could not take the job: {err}") from err
        results.append({"printer": entry.title, "jobs": [{"id": j.job_id, "state": j.state} for j in jobs]})
    await _refresh(entries)
    return {"printers": results}


async def _refresh(entries: list[ConfigEntry]) -> None:
    for entry in entries:
        await entry.runtime_data.async_request_refresh()


def async_register_services(hass: HomeAssistant) -> None:
    """Register the services once for the whole integration."""

    async def handle_print_file(call: ServiceCall) -> dict[str, Any]:
        return await _print_file(hass, call)

    hass.services.async_register(
        DOMAIN,
        SERVICE_PRINT_FILE,
        handle_print_file,
        schema=PRINT_FILE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
