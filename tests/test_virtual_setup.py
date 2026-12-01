"""Unit tests for building the virtual printer's server from the saved settings.

Skipped without aiohttp, because the server module imports it.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
import types
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub

HAVE = importlib.util.find_spec("aiohttp") is not None
if HAVE:
    setup = importlib.import_module("print_hub.virtual_setup")
    client_mod = importlib.import_module("print_hub.client")

ON = {"virtual_enabled": True, "virtual_bind": "192.168.4.140", "virtual_port": 8631, "virtual_networks": "192.168.4.0/24"}


@unittest.skipUnless(HAVE, "aiohttp is not installed")
class BuildTests(unittest.TestCase):
    def client(self):
        return client_mod.PrintHubClient(object(), "192.0.2.13", 631)

    def test_off_by_default(self) -> None:
        self.assertIsNone(setup.build_virtual_server({}, self.client()))
        self.assertIsNone(setup.build_virtual_server({**ON, "virtual_enabled": False}, self.client()))

    def test_a_valid_configuration_builds_a_server_for_that_address_only(self) -> None:
        server = setup.build_virtual_server(ON, self.client())
        self.assertIsNotNone(server)
        self.assertEqual((server._bind, server._port), ("192.168.4.140", 8631))  # noqa: SLF001
        printer = server._printer  # noqa: SLF001
        self.assertEqual(printer.virtual_authority, "192.168.4.140:8631")
        self.assertEqual(printer.real_uri, "ipp://192.0.2.13:631/ipp/print")
        self.assertTrue(printer.client_allowed("192.168.4.7"))
        self.assertFalse(printer.client_allowed("192.168.5.7"))

    def test_the_printer_forwards_through_the_client(self) -> None:
        c = self.client()
        server = setup.build_virtual_server(ON, c)
        self.assertEqual(server._printer.forward, c.forward_raw)  # noqa: SLF001

    def test_invalid_settings_never_open_a_port(self) -> None:
        for change in (
            {"virtual_bind": ""},
            {"virtual_bind": "0.0.0.0"},
            {"virtual_networks": ""},
            {"virtual_networks": "0.0.0.0/0"},
            {"virtual_networks": "8.8.8.0/24"},
            {"virtual_port": 80},
            {"virtual_port": "abc"},
        ):
            self.assertIsNone(setup.build_virtual_server({**ON, **change}, self.client()), change)

    def test_ipv6_authority_has_brackets(self) -> None:
        self.assertEqual(setup.virtual_authority("fd00::5", 8631), "[fd00::5]:8631")
        self.assertEqual(setup.virtual_authority("10.1.2.3", 1234), "10.1.2.3:1234")
        server = setup.build_virtual_server({**ON, "virtual_bind": "fd00::5", "virtual_networks": "fd00::/8"}, self.client())
        self.assertEqual(server._printer.virtual_authority, "[fd00::5]:8631")  # noqa: SLF001

    def test_only_virtual_settings_trigger_a_restart(self) -> None:
        base = {**ON, "destinations": {}, "print_admin_only": False}
        self.assertFalse(setup.settings_changed(base, {**base, "destinations": {"A": {}}, "scan_port": 80}))
        self.assertFalse(setup.settings_changed({}, {"destinations": {"A": {}}}))
        self.assertTrue(setup.settings_changed(base, {**base, "virtual_port": 9999}))
        self.assertTrue(setup.settings_changed(base, {**base, "virtual_networks": "192.168.5.0/24"}))
        self.assertTrue(setup.settings_changed({}, ON))


if __name__ == "__main__":
    unittest.main()
