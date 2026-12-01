"""Check the connection settings the user typed, without needing Home Assistant."""

from __future__ import annotations

from typing import Any

from .client import (
    PrintHubAuthError,
    PrintHubClient,
    PrintHubConnectionError,
    PrintHubError,
)
from .const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    DEFAULT_PORT,
    DEFAULT_SSL,
    DEFAULT_VERIFY_SSL,
    ERROR_CANNOT_CONNECT,
    ERROR_INVALID_AUTH,
    ERROR_UNKNOWN,
)
from .model import PrinterInfo


def build_client(session: Any, data: dict[str, Any]) -> PrintHubClient:
    """Create a client from config entry data."""
    return PrintHubClient(
        session,
        data[CONF_HOST].strip(),
        int(data.get(CONF_PORT, DEFAULT_PORT)),
        tls=bool(data.get(CONF_SSL, DEFAULT_SSL)),
        verify_ssl=bool(data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)),
        username=data.get(CONF_USERNAME) or None,
        password=data.get(CONF_PASSWORD) or None,
    )


def unique_id(data: dict[str, Any]) -> str:
    """Stable id of a printer entry: address and port."""
    return f"{data[CONF_HOST].strip().lower()}:{int(data.get(CONF_PORT, DEFAULT_PORT))}"


async def async_validate(session: Any, data: dict[str, Any]) -> tuple[PrinterInfo | None, str | None]:
    """Try to read the printer. Returns (info, None) or (None, error_key)."""
    if not str(data.get(CONF_HOST, "")).strip():
        return None, ERROR_CANNOT_CONNECT
    try:
        return await build_client(session, data).get_printer(), None
    except PrintHubAuthError:
        return None, ERROR_INVALID_AUTH
    except PrintHubConnectionError:
        return None, ERROR_CANNOT_CONNECT
    except PrintHubError:
        # The device answered but is not a usable IPP printer on this path.
        return None, ERROR_CANNOT_CONNECT
    except Exception:  # noqa: BLE001 - a config flow must never crash on user input
        return None, ERROR_UNKNOWN
