"""HTTP endpoint the dashboard card uses to print a file from the browser.

POST /api/print_hub/print?copies=1&color_mode=...&device_id=...
The body is the raw file (PDF, JPEG or PNG). The request must carry a Home Assistant
access token. Nothing is stored: the file is printed and forgotten.
"""

from __future__ import annotations

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .client import PrintHubAuthError, PrintHubConnectionError, PrintHubError
from .const import DOMAIN
from .print_flow import PrintFileError
from .services import print_data
from .upload import UploadRequestError, parse_length, parse_print_request, read_limited

OPTION_ADMIN_ONLY = "print_admin_only"
MAX_PARALLEL_UPLOADS = 2  # each upload can be 25 MB in memory; this bounds the total


def _entry_for(hass: HomeAssistant, device_id: str | None) -> ConfigEntry | None:
    """The loaded printer entry for a device, or the only one when no device is named."""
    loaded = [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]
    if device_id:
        device = dr.async_get(hass).async_get(device_id)
        if device is None:
            return None
        matches = [e for e in loaded if e.entry_id in device.config_entries]
        return matches[0] if matches else None
    return loaded[0] if len(loaded) == 1 else None


class PrintHubPrintView(HomeAssistantView):
    """Print the file in the request body."""

    url = "/api/print_hub/print"
    name = "api:print_hub:print"
    requires_auth = True  # a valid Home Assistant token is required

    def __init__(self) -> None:
        self._busy = 0

    async def post(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        user = request.get("hass_user")

        try:
            options = parse_print_request(request.query)
        except UploadRequestError as err:
            return self.json_message(str(err), err.status)

        entry = _entry_for(hass, options.device_id)
        if entry is None:
            return self.json_message("no matching printer; pick one with device_id", 404)
        if entry.options.get(OPTION_ADMIN_ONLY, False) and not (user and user.is_admin):
            return self.json_message("only Home Assistant administrators may print", 403)

        if self._busy >= MAX_PARALLEL_UPLOADS:
            return self.json_message("too many uploads at once; try again in a moment", 429)
        self._busy += 1
        try:
            data = await read_limited(request.content.iter_chunked(64 * 1024), parse_length(request.headers.get("Content-Length")))
            jobs = await print_data(
                hass,
                entry,
                data,
                job_name=options.job_name,
                copies=options.copies,
                color_mode=options.color_mode,
                sides=options.sides,
                orientation=options.orientation,
            )
        except UploadRequestError as err:
            return self.json_message(str(err), err.status)
        except PrintFileError as err:
            return self.json_message(str(err), 400)
        except PrintHubAuthError:
            return self.json_message("the printer refused the stored login", 502)
        except PrintHubConnectionError:
            return self.json_message("the printer could not be reached", 502)
        except PrintHubError as err:
            return self.json_message(f"the printer could not take the job: {err}", 502)
        finally:
            self._busy -= 1

        return self.json({"printer": entry.title, "jobs": [{"id": j.job_id, "state": j.state} for j in jobs]})
