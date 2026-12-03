"""Unit tests for the virtual printer settings checks."""

from __future__ import annotations

import importlib
import sys
import types
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
vs = importlib.import_module("print_hub.virtual_settings")

GOOD = {"virtual_enabled": True, "virtual_bind": "192.168.4.140", "virtual_port": 8631, "virtual_networks": "192.168.4.0/24, 192.168.254.0/24"}


class DefaultTests(unittest.TestCase):
    def test_off_and_nobody_allowed_by_default(self) -> None:
        v = vs.virtual_values({})
        self.assertFalse(v["virtual_enabled"])
        self.assertEqual(v["virtual_networks"], "")
        self.assertEqual(v["virtual_bind"], "")

    def test_a_disabled_form_needs_nothing(self) -> None:
        values, errors = vs.prepare_virtual({"virtual_enabled": False})
        self.assertEqual(errors, {})
        self.assertFalse(values["virtual_enabled"])


class ValidTests(unittest.TestCase):
    def test_good_settings(self) -> None:
        values, errors = vs.prepare_virtual(GOOD)
        self.assertEqual(errors, {})
        self.assertEqual(values["virtual_networks"], "192.168.4.0/24, 192.168.254.0/24")

    def test_networks_can_be_typed_in_several_ways(self) -> None:
        for text in ("192.168.4.0/24 192.168.5.0/24", "192.168.4.0/24;192.168.5.0/24", "192.168.4.0/24,\n192.168.5.0/24", "  192.168.4.0/24  "):
            _, errors = vs.prepare_virtual({**GOOD, "virtual_networks": text})
            self.assertEqual(errors, {}, text)
        self.assertEqual(vs.split_networks("a b;c,d\ne"), ["a", "b", "c", "d", "e"])

    def test_private_ranges_are_accepted(self) -> None:
        for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "192.168.4.10", "fd00::/8", "fe80::/10", "127.0.0.0/8"):
            self.assertIsNone(vs.check_network(net), net)

    def test_ipv6_bind(self) -> None:
        _, errors = vs.prepare_virtual({**GOOD, "virtual_bind": "fd00::5", "virtual_networks": "fd00::/8"})
        self.assertEqual(errors, {})


class InvalidTests(unittest.TestCase):
    def test_public_and_world_wide_networks_are_refused(self) -> None:
        for net in ("0.0.0.0/0", "::/0", "8.8.8.0/24", "1.1.1.1", "2001:4860::/32", "2a00::/12"):
            _, errors = vs.prepare_virtual({**GOOD, "virtual_networks": net})
            self.assertEqual(errors, {"virtual_networks": "network_not_private"}, net)

    def test_a_public_network_among_private_ones_is_still_refused(self) -> None:
        _, errors = vs.prepare_virtual({**GOOD, "virtual_networks": "192.168.4.0/24, 8.8.8.0/24"})
        self.assertEqual(errors["virtual_networks"], "network_not_private")

    def test_garbage_networks(self) -> None:
        for net in ("hello", "192.168.4.0/99", "300.1.1.1"):
            _, errors = vs.prepare_virtual({**GOOD, "virtual_networks": net})
            self.assertEqual(errors, {"virtual_networks": "invalid_network"}, net)

    def test_networks_are_required_and_limited(self) -> None:
        for text in ("", "   ", ",;"):
            _, errors = vs.prepare_virtual({**GOOD, "virtual_networks": text})
            self.assertEqual(errors, {"virtual_networks": "networks_required"}, repr(text))
        many = ", ".join(f"10.0.{i}.0/24" for i in range(17))
        _, errors = vs.prepare_virtual({**GOOD, "virtual_networks": many})
        self.assertEqual(errors, {"virtual_networks": "too_many_networks"})

    def test_bind_address(self) -> None:
        for bind, expected in (("", "bind_required"), ("0.0.0.0", "bind_specific"), ("::", "bind_specific"), ("printer.local", "invalid_address"), ("224.0.0.1", "invalid_address"), ("1.2.3", "invalid_address")):
            _, errors = vs.prepare_virtual({**GOOD, "virtual_bind": bind})
            self.assertEqual(errors, {"virtual_bind": expected}, bind)

    def test_port(self) -> None:
        for port in (0, 80, 630, 632, 1023, 65536, -1, "abc", None, "1.5"):
            _, errors = vs.prepare_virtual({**GOOD, "virtual_port": port})
            self.assertEqual(errors, {"virtual_port": "invalid_virtual_port"}, port)
        _, errors = vs.prepare_virtual({**GOOD, "virtual_port": "9100"})
        self.assertEqual(errors, {})
        values, errors = vs.prepare_virtual({**GOOD, "virtual_port": 631})  # the standard IPP port is allowed
        self.assertEqual((errors, values["virtual_port"]), ({}, 631))

    def test_every_error_is_reported_at_once(self) -> None:
        _, errors = vs.prepare_virtual({"virtual_enabled": True, "virtual_bind": "", "virtual_port": 1, "virtual_networks": ""})
        self.assertEqual(set(errors), {"virtual_bind", "virtual_port", "virtual_networks"})


if __name__ == "__main__":
    unittest.main()
