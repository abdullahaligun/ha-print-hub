"""Checking the virtual printer's settings. No Home Assistant imports.

The virtual printer opens a port, so the settings are strict: one specific address, a port
that is not a system port, and an allow list made only of private networks, so a typing
mistake cannot open the printer to the Internet.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

from .const import (
    DEFAULT_VIRTUAL_PORT,
    OPTION_VIRTUAL_BIND,
    OPTION_VIRTUAL_ENABLED,
    OPTION_VIRTUAL_NETWORKS,
    OPTION_VIRTUAL_PORT,
)

MIN_PORT = 1024
IPP_PORT = 631  # the standard IPP port; phones add a printer by address only and always use it
MAX_NETWORKS = 16

VIRTUAL_DEFAULTS: dict[str, Any] = {
    OPTION_VIRTUAL_ENABLED: False,
    OPTION_VIRTUAL_BIND: "",
    OPTION_VIRTUAL_PORT: DEFAULT_VIRTUAL_PORT,
    OPTION_VIRTUAL_NETWORKS: "",
}


def virtual_values(options: dict[str, Any]) -> dict[str, Any]:
    """The saved settings with defaults for anything missing (off, nobody allowed)."""
    return {key: options.get(key, default) for key, default in VIRTUAL_DEFAULTS.items()}


def split_networks(text: str) -> list[str]:
    """Split a typed list of networks on commas, semicolons and white space."""
    return [part for part in re.split(r"[,\s;]+", text or "") if part]


def check_network(text: str) -> str | None:
    """None when the network is acceptable, else an error key."""
    try:
        network = ipaddress.ip_network(text, strict=False)
    except ValueError:
        return "invalid_network"
    # Private, link-local and loopback only. A public range (or 0.0.0.0/0) is refused.
    if not (network.is_private or network.is_link_local or network.is_loopback) or network.prefixlen == 0:
        return "network_not_private"
    return None


def _port_ok(port: int) -> bool:
    return port == IPP_PORT or MIN_PORT <= port <= 65535


def prepare_virtual(submitted: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Check the form. Returns (values to save, errors by field)."""
    enabled = bool(submitted.get(OPTION_VIRTUAL_ENABLED, False))
    bind = str(submitted.get(OPTION_VIRTUAL_BIND, "") or "").strip()
    networks_text = str(submitted.get(OPTION_VIRTUAL_NETWORKS, "") or "")
    try:
        port = int(submitted.get(OPTION_VIRTUAL_PORT, DEFAULT_VIRTUAL_PORT))
    except (TypeError, ValueError):
        port = 0

    errors: dict[str, str] = {}
    networks = split_networks(networks_text)
    if enabled:
        try:
            address = ipaddress.ip_address(bind)
            if address.is_unspecified:
                errors[OPTION_VIRTUAL_BIND] = "bind_specific"
            elif address.is_multicast:
                errors[OPTION_VIRTUAL_BIND] = "invalid_address"
        except ValueError:
            errors[OPTION_VIRTUAL_BIND] = "bind_required" if not bind else "invalid_address"
        if not _port_ok(port):
            errors[OPTION_VIRTUAL_PORT] = "invalid_virtual_port"
        if not networks:
            errors[OPTION_VIRTUAL_NETWORKS] = "networks_required"
        elif len(networks) > MAX_NETWORKS:
            errors[OPTION_VIRTUAL_NETWORKS] = "too_many_networks"
        else:
            for network in networks:
                problem = check_network(network)
                if problem:
                    errors[OPTION_VIRTUAL_NETWORKS] = problem
                    break

    values = {
        OPTION_VIRTUAL_ENABLED: enabled,
        OPTION_VIRTUAL_BIND: bind,
        OPTION_VIRTUAL_PORT: port if _port_ok(port) else DEFAULT_VIRTUAL_PORT,
        OPTION_VIRTUAL_NETWORKS: ", ".join(networks),
    }
    return values, errors
