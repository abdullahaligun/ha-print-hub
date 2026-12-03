"""The mDNS announcement of the virtual printer."""

from __future__ import annotations

import importlib
import socket
import sys
import types
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
va = importlib.import_module("print_hub.virtual_advert")


class AdvertTests(unittest.TestCase):
    def test_announces_only_the_virtual_address(self) -> None:
        a = va.advert("HP Smart Tank", "192.168.4.140", 631, "/ipp/print", "01ABCDEF")
        self.assertEqual(a["type_"], "_ipp._tcp.local.")
        self.assertEqual(a["port"], 631)
        self.assertEqual(a["addresses"], [socket.inet_aton("192.168.4.140")])
        self.assertEqual(a["properties"]["rp"], "ipp/print")
        self.assertTrue(a["name"].endswith("._ipp._tcp.local."))
        self.assertTrue(a["server"].endswith(".local."))

    def test_no_real_printer_address_leaks(self) -> None:
        a = va.advert("Printer", "192.168.4.140", 631, "/ipp/print", "x")
        text = repr(a)
        self.assertNotIn("192.168.6", text)

    def test_odd_names_stay_valid(self) -> None:
        a = va.advert("   ", "10.0.0.5", 8631, "/ipp/print", "Ab_ç!")
        self.assertIn("Printer", a["name"])
        self.assertRegex(a["server"], r"^print-hub-[a-z0-9-]+\.local\.$")
        long = va.advert("x" * 200, "10.0.0.5", 8631, "/ipp/print", "x")
        self.assertLessEqual(len(long["properties"]["ty"]), 48)

    def test_ipv6_address_is_packed(self) -> None:
        a = va.advert("P", "fd00::1", 631, "/ipp/print", "x")
        self.assertEqual(len(a["addresses"][0]), 16)


if __name__ == "__main__":
    unittest.main()
