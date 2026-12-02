"""Unit tests for the entity descriptions."""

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
model = importlib.import_module("print_hub.model")
defs = importlib.import_module("print_hub.sensor_defs")

INFO = model.parse_printer(
    {
        "printer-state": [4],
        "printer-state-reasons": ["media-low-warning"],
        "printer-state-message": ["Printing"],
        "printer-is-accepting-jobs": [True],
        "queued-job-count": [2],
        "printer-up-time": [3600],
        "printer-impressions-completed": [120],
        "printer-firmware-string-version": ["FW9"],
        "printer-alert-description": ["Low on paper"],
        "media-ready": ["iso_a4_210x297mm"],
        "marker-names": ["black", "color"],
        "marker-levels": [90, -1],
    }
)
EMPTY = model.parse_printer({})


def _by_key(items):
    return {d.key: d for d in items}


class SensorTests(unittest.TestCase):
    def test_keys_are_unique(self) -> None:
        keys = [d.key for d in defs.SENSORS] + [d.key for d in defs.BINARY_SENSORS]
        self.assertEqual(len(keys), len(set(keys)))

    def test_values_from_a_busy_printer(self) -> None:
        s = _by_key(defs.SENSORS)
        self.assertEqual(s["state"].value(INFO), "processing")
        self.assertEqual(s["state_reasons"].value(INFO), "media-low-warning")
        self.assertEqual(s["state_message"].value(INFO), "Printing")
        self.assertEqual(s["queued_jobs"].value(INFO), 2)
        self.assertEqual(s["alerts"].value(INFO), 1)
        self.assertEqual(s["uptime"].value(INFO), 3600)
        self.assertEqual(s["pages"].value(INFO), 120)
        self.assertEqual(s["media_ready"].value(INFO), "iso_a4_210x297mm")
        self.assertEqual(s["firmware"].value(INFO), "FW9")

    def test_empty_printer_gives_none_not_errors(self) -> None:
        for d in defs.SENSORS:
            value = d.value(EMPTY)
            if d.key == "state":
                self.assertEqual(value, "unknown")
            elif d.key == "alerts":
                self.assertEqual(value, 0)
            elif d.key == "problem_cause":
                self.assertEqual(value, "none")
            else:
                self.assertIsNone(value, d.key)

    def test_enum_state_is_always_in_options(self) -> None:
        state = _by_key(defs.SENSORS)["state"]
        for code in (3, 4, 5, 99, None):
            attrs = {} if code is None else {"printer-state": [code]}
            self.assertIn(state.value(model.parse_printer(attrs)), state.options)

    def test_problem_cause_names_the_problem(self) -> None:
        def cause(attrs):
            return defs.problem_cause(model.parse_printer(attrs))

        # the real printer: a warning alert whose text is "trayEmpty", plus harmless notices
        real = {
            "printer-state-reasons": ["media-empty-report"],
            "printer-alert": ["code=unknown;severity=other;group=other", "code=unknown;severity=warning;group=other"],
            "printer-alert-description": ["genuine cartridge", "trayEmpty"],
        }
        self.assertEqual(cause(real), "paper_empty")
        self.assertEqual(cause({"printer-state-reasons": ["media-jam-error"]}), "paper_jam")
        self.assertEqual(cause({"printer-state-reasons": ["marker-supply-low-warning"]}), "ink_low")
        self.assertEqual(cause({"printer-state-reasons": ["marker-supply-empty-error"]}), "ink_empty")
        self.assertEqual(cause({"printer-state-reasons": ["door-open-error"]}), "cover_open")
        self.assertEqual(cause({"printer-alert-description": ["Something odd"]}), "other")
        self.assertEqual(cause({"printer-state-reasons": ["media-empty-report"]}), "none")  # a report, not a problem
        self.assertEqual(cause({}), "none")
        # the cause is "none" exactly when the problem sensor is off
        for attrs in (real, {}, {"printer-alert-description": ["x"]}, {"printer-state-reasons": ["media-jam-error"]}):
            info = model.parse_printer(attrs)
            self.assertEqual(defs.problem_cause(info) != "none", info.has_problem)
        # an unknown text still reaches the user, in the attributes
        sensor = _by_key(defs.SENSORS)["problem_cause"]
        odd = model.parse_printer({"printer-alert-description": ["Something odd"]})
        self.assertEqual(sensor.attributes(odd), {"details": ["Something odd"]})
        self.assertEqual(sensor.attributes(EMPTY), {})
        for attrs in (real, {}, {"printer-alert-description": ["x"]}):
            self.assertIn(sensor.value(model.parse_printer(attrs)), sensor.options)

    def test_binary_sensors(self) -> None:
        b = _by_key(defs.BINARY_SENSORS)
        self.assertTrue(b["accepting_jobs"].value(INFO))
        self.assertTrue(b["problem"].value(INFO))  # alert present
        self.assertIsNone(b["accepting_jobs"].value(EMPTY))
        self.assertFalse(b["problem"].value(EMPTY))

    def test_markers(self) -> None:
        self.assertEqual(defs.marker_key(0), "ink_0")
        self.assertEqual(defs.marker_value(INFO, 0), 90)
        self.assertIsNone(defs.marker_value(INFO, 1))  # unknown level
        self.assertIsNone(defs.marker_value(INFO, 5))  # out of range
        self.assertEqual(defs.marker_name(INFO, 1), "color")
        self.assertEqual(defs.marker_name(INFO, 5), "Ink 6")

    def test_ink_colors_get_a_translated_name(self) -> None:
        info = model.parse_printer({"marker-names": ["cyan ink", "magenta ink", "yellow ink", "black ink", "Waste"]})
        self.assertEqual([defs.marker_color_key(info, i) for i in range(5)], ["cyan", "magenta", "yellow", "black", None])
        self.assertIsNone(defs.marker_color_key(info, 9))
        # a colour only in marker-colors still counts, and "blackberry" does not
        info2 = model.parse_printer({"marker-names": ["Tank 1", "blackberry"], "marker-colors": ["#00FFFF", "none"]})
        self.assertIsNone(defs.marker_color_key(info2, 1))

    def test_page_counter_is_optional(self) -> None:
        optional = [d.key for d in defs.SENSORS if d.optional]
        self.assertEqual(optional, ["last_job", "pages"])


if __name__ == "__main__":
    unittest.main()
