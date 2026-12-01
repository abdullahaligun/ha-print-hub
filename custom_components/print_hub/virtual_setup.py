"""Builds the virtual printer's server from the saved settings. No Home Assistant imports."""

from __future__ import annotations

import ipaddress
from typing import Any

from .client import PrintHubClient
from .const import OPTION_VIRTUAL_BIND, OPTION_VIRTUAL_ENABLED, OPTION_VIRTUAL_NETWORKS, OPTION_VIRTUAL_PORT
from .virtual_printer import VirtualPrinter
from .virtual_server import VirtualServer
from .virtual_settings import prepare_virtual, split_networks, virtual_values

VIRTUAL_PATH = "/ipp/print"


def virtual_authority(bind: str, port: int) -> str:
    """host:port as a client writes it; an IPv6 address needs square brackets."""
    address = ipaddress.ip_address(bind)
    return f"[{bind}]:{port}" if address.version == 6 else f"{bind}:{port}"


def settings_changed(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """Did any virtual printer setting change? Only then does the server need a restart."""
    return virtual_values(old) != virtual_values(new)


def build_virtual_server(options: dict[str, Any], client: PrintHubClient) -> VirtualServer | None:
    """The server to start, or None when the virtual printer is off or its settings are not valid.

    The settings are checked again here even though the options screen checks them: options
    can be edited in other ways, and this port is the one thing that must never open by mistake.
    """
    values = virtual_values(options)
    if not values[OPTION_VIRTUAL_ENABLED]:
        return None
    checked, errors = prepare_virtual(values)
    if errors:
        return None
    printer = VirtualPrinter(
        forward=client.forward_raw,
        real_uri=client.printer_uri,
        virtual_authority=virtual_authority(checked[OPTION_VIRTUAL_BIND], checked[OPTION_VIRTUAL_PORT]),
        allowed_networks=split_networks(checked[OPTION_VIRTUAL_NETWORKS]),
        path=VIRTUAL_PATH,
    )
    return VirtualServer(printer, checked[OPTION_VIRTUAL_BIND], checked[OPTION_VIRTUAL_PORT])
