"""Unit tests for the printer model. Run: python -m unittest discover -s tests"""

from __future__ import annotations

import importlib
import sys
import types
import unittest
from pathlib import Path

# Load the package without running its __init__ (which needs Home Assistant).
_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
model = importlib.import_module("print_hub.model")


class ParsePrinterTests(unittest.TestCase):
    def test_typical_idle_printer(self) -> None:
        info = model.parse_printer(
            {
                "printer-state": [3],
                "printer-state-reasons": ["none"],
                "printer-is-accepting-jobs": [True],
                "queued-job-count": [0],
                "printer-up-time": [12345],
                "printer-make-and-model": ["Example 100"],
                "printer-firmware-string-version": ["FW1"],
                "media-ready": ["iso_a4_210x297mm", "iso_a5_148x210mm"],
                "marker-names": ["black", "cyan"],
                "marker-levels": [80, 55],
                "marker-colors": ["#000000", "#00ffff"],
                "marker-types": ["ink-cartridge", "ink-cartridge"],
                "marker-low-levels": [10, 10],
            }
        )
        self.assertEqual(info.state, "idle")
        self.assertEqual(info.state_reasons, ())
        self.assertTrue(info.accepting_jobs)
        self.assertEqual(info.queued_jobs, 0)
        self.assertEqual(info.uptime_s, 12345)
        self.assertEqual(info.firmware, "FW1")
        self.assertEqual(info.media_ready, ("iso_a4_210x297mm", "iso_a5_148x210mm"))
        self.assertEqual([m.name for m in info.markers], ["black", "cyan"])
        self.assertEqual([m.level for m in info.markers], [80, 55])
        self.assertEqual(info.markers[1].color, "#00ffff")
        self.assertFalse(info.has_problem)

    def test_unknown_levels_become_none(self) -> None:
        info = model.parse_printer({"marker-names": ["a", "b", "c"], "marker-levels": [-1, -2, 101]})
        self.assertEqual([m.level for m in info.markers], [None, None, None])

    def test_missing_attribute_lists_do_not_crash(self) -> None:
        info = model.parse_printer({"marker-names": ["only"], "marker-levels": []})
        self.assertEqual(info.markers[0].level, None)
        self.assertIsNone(info.markers[0].color)

    def test_empty_attributes(self) -> None:
        info = model.parse_printer({})
        self.assertEqual(info.state, "unknown")
        self.assertIsNone(info.accepting_jobs)
        self.assertEqual(info.markers, ())
        self.assertEqual(info.state_message, "")

    def test_state_codes(self) -> None:
        self.assertEqual(model.parse_printer({"printer-state": [4]}).state, "processing")
        self.assertEqual(model.parse_printer({"printer-state": [5]}).state, "stopped")
        self.assertEqual(model.parse_printer({"printer-state": [99]}).state, "unknown")

    def test_problem_detection(self) -> None:
        self.assertTrue(model.parse_printer({"printer-state-reasons": ["media-empty-error"]}).has_problem)
        self.assertTrue(model.parse_printer({"printer-alert-description": ["Ink low"]}).has_problem)
        self.assertFalse(model.parse_printer({"printer-state-reasons": ["none"]}).has_problem)

    def test_genuine_cartridge_notices_are_not_problems(self) -> None:
        """A real HP Smart Tank sends eight 'genuineHP' entries with severity=other."""
        info = model.parse_printer(
            {
                "printer-alert": ["code=unknown;severity=other;group=other"] * 8,
                "printer-alert-description": ["genuineHP"] * 8,
                "printer-state-reasons": ["none"],
            }
        )
        self.assertEqual(info.alerts, ())
        self.assertEqual(len(info.notices), 8)
        self.assertFalse(info.has_problem)

    def test_severe_alerts_count(self) -> None:
        info = model.parse_printer(
            {
                "printer-alert": ["code=inkLow;severity=warning;group=other", "code=unknown;severity=other;group=other"],
                "printer-alert-description": ["Ink low", "genuineHP"],
            }
        )
        self.assertEqual(info.alerts, ("Ink low",))
        self.assertEqual(info.notices, ("genuineHP",))
        self.assertTrue(info.has_problem)

    def test_alerts_without_severity_still_count(self) -> None:
        """Nothing says it is harmless, so it stays an alert (also when the lists do not line up)."""
        info = model.parse_printer({"printer-alert-description": ["Door open"], "printer-alert": ["a", "b"]})
        self.assertEqual(info.alerts, ("Door open",))

    def test_negative_uptime_is_none(self) -> None:
        self.assertIsNone(model.parse_printer({"printer-up-time": [-1]}).uptime_s)


if __name__ == "__main__":
    unittest.main()
