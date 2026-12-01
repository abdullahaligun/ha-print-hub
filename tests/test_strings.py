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

    def test_every_language_file_matches_english(self) -> None:
        """Any translations/<lang>.json, including ones added by contributors, is checked here."""
        import re

        def flatten(node, prefix=""):
            if isinstance(node, dict):
                for key, value in node.items():
                    yield from flatten(value, f"{prefix}.{key}" if prefix else key)
            else:
                yield prefix, node

        english = dict(flatten(_load(_PKG / "translations" / "en.json")))
        placeholders = lambda text: sorted(re.findall(r"\{[^}]*\}", text))  # noqa: E731
        files = sorted((_PKG / "translations").glob("*.json"))
        self.assertGreaterEqual(len(files), 2, "expected at least English and Turkish")
        for path in files:
            with self.subTest(language=path.stem):
                self.assertRegex(path.stem, r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$", "file name must be a language code, for example de or pt-BR")
                data = dict(flatten(_load(path)))
                self.assertEqual(sorted(set(english) - set(data)), [], "keys missing from the translation")
                self.assertEqual(sorted(set(data) - set(english)), [], "keys that do not exist in English")
                for key, value in data.items():
                    self.assertIsInstance(value, str, key)
                    self.assertTrue(value.strip(), f"empty text for {key}")
                    self.assertEqual(placeholders(value), placeholders(english[key]), f"placeholders differ in {key}")

    def test_turkish_is_really_translated(self) -> None:
        tr = _load(_PKG / "translations" / "tr.json")
        en = _load(_PKG / "translations" / "en.json")
        self.assertNotEqual(tr["entity"]["sensor"]["state"]["name"], en["entity"]["sensor"]["state"]["name"])
        self.assertNotEqual(tr["config"]["error"]["cannot_connect"], en["config"]["error"]["cannot_connect"])

    def test_options_screen_is_fully_translated(self) -> None:
        """Every destination field, menu entry, step and error the options flow can show has a text."""
        import re

        ol = importlib.import_module("print_hub.options_logic")
        options = _load(_PKG / "strings.json")["options"]
        data = options["step"]["destination"]["data"]
        for field in ol.all_field_names():
            self.assertIn(field, data, f"no label for the field '{field}'")
        for menu in ("add_destination", "edit_destination", "remove_destination"):
            self.assertIn(menu, options["step"]["init"]["menu_options"])
            self.assertIn(menu, options["step"], f"no step text for {menu}")
        self.assertIn("destination", options["step"])
        selector = _load(_PKG / "strings.json")["selector"]["destination_type"]["options"]
        dc = importlib.import_module("print_hub.destination_config")
        self.assertEqual(set(selector), set(dc.DESTINATION_TYPES))

        sources = "\n".join((_PKG / name).read_text(encoding="utf-8") for name in ("destination_config.py", "options_logic.py", "config_flow.py"))
        used = set(re.findall(r'errors\[[^\]]+\]\s*=\s*"(\w+)"', sources))
        used |= set(re.findall(r'return \{"(?:type|base)": "(\w+)"\}', sources))
        used |= set(re.findall(r'raise ValueError\("(\w+)"\)', sources))
        used -= {"unknown"}
        translated = set(options["error"])
        self.assertTrue(used, "found no error keys to check")
        self.assertTrue(used <= translated, f"errors without a text: {sorted(used - translated)}")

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
        schema_fields = set(re.findall(r'vol\.(?:Optional|Required)\("(\w+)"', code))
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
