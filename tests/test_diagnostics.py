"""The diagnostics report must be useful for support and must not leak anything private."""

from __future__ import annotations

import importlib
import json
import sys
import types
import unittest
from dataclasses import replace
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
model = importlib.import_module("print_hub.model")
health_mod = importlib.import_module("print_hub.health")
diag = importlib.import_module("print_hub.diag_data")

SECRETS = [
    "192.168.9.77",  # printer address
    "printer-admin",
    "S3cr3t-pass",
    "Kitchen NAS",  # destination name
    "/media/private-scans",
    "mom@example.org",
    "smtp.example.org",
    "BEGIN OPENSSH PRIVATE KEY",
    "SHA256:abcdef",
    "Salon",  # printer location
    "tax-return-2026.pdf",  # job name
    "192.168.4.140",  # virtual printer listen address
    "10.20.30.0/24",
]

DATA = {"host": "192.168.9.77", "port": 631, "ssl": False, "verify_ssl": False, "username": "printer-admin", "password": "S3cr3t-pass"}
OPTIONS = {
    "print_admin_only": True,
    "scan_port": 443,
    "scan_ssl": True,
    "virtual_enabled": True,
    "virtual_bind": "192.168.4.140",
    "virtual_port": 6631,
    "virtual_networks": "10.20.30.0/24\n192.168.1.0/24",
    "destinations": {
        "Kitchen NAS": {"type": "folder", "folder": "/media/private-scans"},
        "Mom": {"type": "email", "recipients": ["mom@example.org"], "host": "smtp.example.org", "password": "S3cr3t-pass"},
        "Backup": {"type": "sftp", "private_key": "BEGIN OPENSSH PRIVATE KEY", "host_key_fingerprint": "SHA256:abcdef"},
    },
    "some_future_secret_setting": "S3cr3t-pass",
}

INFO = replace(
    model.parse_printer(
        {
            "printer-state": [3],
            "printer-make-and-model": ["HP Smart Tank 580-590 series"],
            "printer-location": ["Salon"],
            "marker-names": ["cyan ink"],
            "marker-levels": [100],
            "printer-alert-description": ["trayEmpty"],
        }
    ),
    last_job=model.Job(4, "tax-return-2026.pdf", "completed"),
    active_job=model.Job(5, "tax-return-2026.pdf", "processing"),
)
HEALTH = health_mod.Health(ipp_connect_ms=12.5, web_connect_ms=9.0, ipp_response_ms=80.0)


class DiagnosticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.report = diag.build_diagnostics("0.1.0", DATA, OPTIONS, INFO, HEALTH)
        self.text = json.dumps(self.report)

    def test_nothing_private_is_in_the_report(self) -> None:
        for secret in SECRETS:
            self.assertNotIn(secret, self.text, secret)

    def test_a_setting_nobody_listed_cannot_leak(self) -> None:
        self.assertNotIn("some_future_secret_setting", self.text)

    def test_what_support_needs_is_there(self) -> None:
        r = self.report
        self.assertEqual(r["version"], "0.1.0")
        self.assertEqual(r["connection"], {"port": 631, "tls": False, "verify_tls": False, "uses_credentials": True})
        self.assertEqual(r["scan_destinations"], {"count": 3, "by_type": {"folder": 1, "email": 1, "sftp": 1}})
        self.assertEqual(r["virtual_printer"]["network_count"], 2)
        self.assertTrue(r["virtual_printer"]["listen_address_set"])
        self.assertEqual(r["printer"]["model"], "HP Smart Tank 580-590 series")
        self.assertEqual(r["printer"]["alerts"], ["trayEmpty"])
        self.assertEqual(r["printer"]["markers"][0]["level"], 100)
        self.assertEqual(r["printer"]["last_job"], {"job_id": 4, "state": "completed", "reasons": []})
        self.assertTrue(r["connection_health"]["print_port_open"])

    def test_report_is_plain_json(self) -> None:
        json.loads(self.text)

    def test_printer_that_never_answered(self) -> None:
        r = diag.build_diagnostics("0.1.0", {"port": 631}, {}, None, None)
        self.assertIsNone(r["printer"])
        self.assertIsNone(r["connection_health"])
        self.assertFalse(r["connection"]["uses_credentials"])
        self.assertEqual(r["scan_destinations"]["count"], 0)
        self.assertEqual(r["virtual_printer"]["network_count"], 0)

    def test_odd_saved_destinations_do_not_crash(self) -> None:
        self.assertEqual(diag.build_diagnostics("v", {}, {"destinations": ["not", "a", "dict"]}, None, None)["scan_destinations"]["count"], 0)
        self.assertEqual(diag.build_diagnostics("v", {}, {"destinations": {"x": "text"}}, None, None)["scan_destinations"]["by_type"], {"unknown": 1})

    def test_the_platform_file_uses_only_the_safe_builder(self) -> None:
        source = (_PKG / "diagnostics.py").read_text(encoding="utf-8")
        self.assertIn("build_diagnostics(", source)
        self.assertNotIn("entry.as_dict", source)


if __name__ == "__main__":
    unittest.main()
