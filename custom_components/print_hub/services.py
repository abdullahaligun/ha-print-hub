"""The print_hub.print_file and print_hub.scan services."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .client import PrintHubError
from .const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL, DOMAIN
from .destination_config import build_delivery
from .escl import COLOR_MODES as SCAN_COLORS
from .escl import FORMATS, PAPER_SIZES, SOURCE_KEYS, EsclError
from .files import read_document
from .options_logic import OPTION_KEY, get_destinations, with_fingerprint
from .print_flow import PrintFileError, print_bytes
from .printing import COLOR_MODES, ORIENTATIONS, SIDES
from .scan_flow import ScanDeliveryError, run_scan
from .scanner import EsclClient

SERVICE_PRINT_FILE = "print_file"
SERVICE_SCAN = "scan"
DEFAULT_SCAN_PORT = 443  # most scanners serve eSCL over TLS; 80 is common too
OPTION_SCAN_PORT = "scan_port"
OPTION_SCAN_SSL = "scan_ssl"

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

SCAN_SCHEMA = vol.Schema(
    {
        vol.Optional("device_id"): vol.All(cv.ensure_list, [cv.string]),
        vol.Required("destinations"): vol.All(cv.ensure_list, [cv.string], vol.Length(min=1)),
        vol.Optional("source", default="platen"): vol.In(tuple(SOURCE_KEYS)),
        vol.Optional("color", default="color"): vol.In(tuple(SCAN_COLORS)),
        vol.Optional("resolution", default=300): vol.All(vol.Coerce(int), vol.Range(min=75, max=1200)),
        vol.Optional("document_format", default="pdf"): vol.In(tuple(FORMATS)),
        vol.Optional("paper", default="a4"): vol.In(tuple(PAPER_SIZES)),
        vol.Optional("max_pages", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=50)),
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


async def print_data(
    hass: HomeAssistant,
    entry: ConfigEntry,
    data: bytes,
    *,
    job_name: str = "Print Hub",
    copies: int = 1,
    color_mode: str | None = None,
    sides: str | None = None,
    orientation: str | None = None,
) -> list[Any]:
    """Print a document on one printer. Raises PrintFileError (the user's file or choice is
    wrong) or PrintHubError (the printer refused or could not be reached). Shared by the
    service and the upload endpoint."""
    coordinator = entry.runtime_data
    jobs = await print_bytes(
        coordinator.client,
        data,
        coordinator.data.document_formats,
        hass.async_add_executor_job,
        job_name=job_name,
        copies=copies,
        color_mode=color_mode,
        sides=sides,
        orientation=orientation,
    )
    await coordinator.async_request_refresh()
    return jobs


async def _print_file(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    entries = _target_entries(hass, call)
    try:
        data = await hass.async_add_executor_job(read_document, call.data["file"], hass.config.is_allowed_path)
    except PrintFileError as err:
        raise ServiceValidationError(str(err)) from err

    results: list[dict[str, Any]] = []
    for entry in entries:
        try:
            jobs = await print_data(
                hass,
                entry,
                data,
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
    return {"printers": results}


async def _refresh(entries: list[ConfigEntry]) -> None:
    for entry in entries:
        await entry.runtime_data.async_request_refresh()


def _scanner_for(hass: HomeAssistant, entry: ConfigEntry) -> EsclClient:
    """The eSCL client for a printer: same address and login, scan port from the options."""
    verify = entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)
    return EsclClient(
        async_get_clientsession(hass, verify_ssl=verify),
        entry.data[CONF_HOST].strip(),
        int(entry.options.get(OPTION_SCAN_PORT, DEFAULT_SCAN_PORT)),
        tls=bool(entry.options.get(OPTION_SCAN_SSL, True)),
        verify_ssl=verify,
        username=entry.data.get(CONF_USERNAME) or None,
        password=entry.data.get(CONF_PASSWORD) or None,
    )


def _remember_fingerprint(hass: HomeAssistant, entry: ConfigEntry, destination: str, fingerprint: str) -> None:
    """Called from the worker thread after an SFTP upload: pin the server key once."""

    def save() -> None:
        updated = with_fingerprint(get_destinations(dict(entry.options)), destination, fingerprint)
        if updated is not None:
            hass.config_entries.async_update_entry(entry, options={**entry.options, OPTION_KEY: updated})

    hass.loop.call_soon_threadsafe(save)


async def _scan(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    entries = _target_entries(hass, call)
    if len(entries) != 1:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="several_printers")
    entry = entries[0]

    saved = get_destinations(dict(entry.options))
    wanted: list[str] = list(dict.fromkeys(call.data["destinations"]))  # keep the order, drop repeats
    unknown = [n for n in wanted if n not in saved]
    if unknown:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_destination",
            translation_placeholders={"name": ", ".join(unknown), "available": ", ".join(saved) or "-"},
        )

    try:
        deliveries = [
            build_delivery(saved[name], hass.config.is_allowed_path, _fingerprint_saver(hass, entry, name))
            for name in wanted
        ]
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err

    try:
        report = await run_scan(
            _scanner_for(hass, entry),
            deliveries,
            hass.async_add_executor_job,
            now=dt_util.now().replace(tzinfo=None),  # local time for file names
            source=SOURCE_KEYS[call.data["source"]],
            color=call.data["color"],
            resolution=call.data["resolution"],
            document_format=call.data["document_format"],
            paper=call.data["paper"],
            max_pages=call.data["max_pages"],
        )
    except EsclError as err:
        raise ServiceValidationError(str(err)) from err
    except ScanDeliveryError as err:
        raise HomeAssistantError(str(err)) from err
    except PrintHubError as err:
        raise HomeAssistantError(f"The scan failed: {err}") from err

    return {
        "pages": report.pages,
        "results": [{"destination": n, "kind": r.kind, "ok": r.ok, "detail": r.detail} for n, r in zip(wanted, report.results)],
    }


def _fingerprint_saver(hass: HomeAssistant, entry: ConfigEntry, name: str):
    return lambda fingerprint: _remember_fingerprint(hass, entry, name, fingerprint)


def async_register_services(hass: HomeAssistant) -> None:
    """Register the services once for the whole integration."""

    async def handle_print_file(call: ServiceCall) -> dict[str, Any]:
        return await _print_file(hass, call)

    async def handle_scan(call: ServiceCall) -> dict[str, Any]:
        return await _scan(hass, call)

    hass.services.async_register(
        DOMAIN, SERVICE_PRINT_FILE, handle_print_file, schema=PRINT_FILE_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SCAN, handle_scan, schema=SCAN_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
