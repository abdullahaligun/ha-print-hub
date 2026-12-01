"""Checks that the translation files cover every entity and stay in sync."""

from __future__ import annotations

import ast
import importlib
import json
import sys
import types
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
defs = importlib.import_module("print_hub.sensor_defs")


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class TranslationTests(unittest.TestCase):
    def test_english_matches_strings(self) -> None:
        self.assertEqual(_load(_PKG / "strings.json"), _load(_PKG / "translations" / "en.json"))

    def test_every_sensor_has_a_name(self) -> None:
        entity = _load(_PKG / "strings.json")["entity"]
        for d in defs.SENSORS:
            self.assertIn("name", entity["sensor"].get(d.key, {}), d.key)
        for d in defs.BINARY_SENSORS:
            self.assertIn("name", entity["binary_sensor"].get(d.key, {}), d.key)

    def test_enum_states_are_translated(self) -> None:
        state = _load(_PKG / "strings.json")["entity"]["sensor"]["state"]["state"]
        for option in defs.STATES:
            self.assertIn(option, state)

    def test_config_flow_errors_are_translated(self) -> None:
        errors = _load(_PKG / "strings.json")["config"]["error"]
        for key in ("cannot_connect", "invalid_auth", "unknown"):
            self.assertIn(key, errors)

    def test_all_python_files_parse(self) -> None:
        for f in _PKG.glob("*.py"):
            ast.parse(f.read_text(encoding="utf-8"), filename=str(f))


if __name__ == "__main__":
    unittest.main()
