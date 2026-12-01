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

    def test_service_fields_agree_everywhere(self) -> None:
        """services.yaml, the translations and the voluptuous schema must list the same fields."""
        import re

        yaml_text = (_PKG / "services.yaml").read_text(encoding="utf-8")
        yaml_fields = set(re.findall(r"^    (\w+):\s*$", yaml_text.split("  fields:")[1], re.M))
        strings = _load(_PKG / "strings.json")
        translated = set(strings["services"]["print_file"]["fields"])
        code = (_PKG / "services.py").read_text(encoding="utf-8")
        schema_fields = set(re.findall(r'vol\.(?:Optional|Required)\("(\w+)"', code)) - {"device_id"}
        self.assertEqual(yaml_fields, translated)
        self.assertEqual(yaml_fields, schema_fields)
        for field in translated:
            self.assertIn("name", strings["services"]["print_file"]["fields"][field])
            self.assertIn("description", strings["services"]["print_file"]["fields"][field])

    def test_select_options_are_translated(self) -> None:
        import re

        yaml_text = (_PKG / "services.yaml").read_text(encoding="utf-8")
        selectors = _load(_PKG / "strings.json")["selector"]
        for key in ("color_mode", "sides", "orientation"):
            match = re.search(rf"translation_key: {key}\s+options:\n((?:[ ]+- \S+\n)+)", yaml_text)
            self.assertIsNotNone(match, key)
            options = re.findall(r"- (\S+)", match.group(1))
            self.assertTrue(options, key)
            for option in options:
                self.assertIn(option, selectors[key]["options"], f"{key}:{option}")

    def test_service_exception_keys_exist(self) -> None:
        import re

        code = (_PKG / "services.py").read_text(encoding="utf-8")
        used = set(re.findall(r'translation_key="(\w+)"', code)) | set(re.findall(r'"(no_printer|several_printers)"', code))
        known = set(_load(_PKG / "strings.json")["exceptions"])
        self.assertTrue(used <= known, used - known)

    def test_all_python_files_parse(self) -> None:
        for f in _PKG.glob("*.py"):
            ast.parse(f.read_text(encoding="utf-8"), filename=str(f))


if __name__ == "__main__":
    unittest.main()
