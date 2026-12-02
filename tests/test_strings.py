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
        for menu in ("add_destination", "edit_destination", "remove_destination", "settings", "virtual_printer"):
            self.assertIn(menu, options["step"]["init"]["menu_options"])
            self.assertIn(menu, options["step"], f"no step text for {menu}")
        self.assertIn("destination", options["step"])
        selector = _load(_PKG / "strings.json")["selector"]["destination_type"]["options"]
        dc = importlib.import_module("print_hub.destination_config")
        self.assertEqual(set(selector), set(dc.DESTINATION_TYPES))

        sources = "\n".join(
            (_PKG / name).read_text(encoding="utf-8")
            for name in ("destination_config.py", "options_logic.py", "config_flow.py", "virtual_settings.py")
        )
        used = set(re.findall(r'errors\[[^\]]+\]\s*=\s*"(\w+)"', sources))
        used |= set(re.findall(r'return "(invalid_network|network_not_private)"', sources))  # check_network's answers
        vdata = _load(_PKG / "strings.json")["options"]["step"]["virtual_printer"]["data"]
        self.assertEqual(set(vdata), {"virtual_enabled", "virtual_bind", "virtual_port", "virtual_networks"})
        used |= set(re.findall(r'return \{"(?:type|base)": "(\w+)"\}', sources))
        used |= set(re.findall(r'raise ValueError\("(\w+)"\)', sources))
        used -= {"unknown"}
        translated = set(options["error"])
        self.assertTrue(used, "found no error keys to check")
        self.assertTrue(used <= translated, f"errors without a text: {sorted(used - translated)}")

    def test_every_sensor_has_a_name(self) -> None:
        entity = _load(_PKG / "strings.json")["entity"]
        for d in (*defs.SENSORS, *defs.HEALTH_SENSORS):
            self.assertIn("name", entity["sensor"].get(d.key, {}), d.key)
        for d in (*defs.BINARY_SENSORS, *defs.HEALTH_BINARY_SENSORS):
            self.assertIn("name", entity["binary_sensor"].get(d.key, {}), d.key)

    def test_ink_color_names_are_translated(self) -> None:
        for path in [_PKG / "strings.json", *(_PKG / "translations").glob("*.json")]:
            sensor = _load(path)["entity"]["sensor"]
            for color in defs.INK_COLORS:
                self.assertIn("name", sensor.get(f"ink_{color}", {}), f"{path.name}: ink_{color}")

    def test_enum_states_are_translated(self) -> None:
        state = _load(_PKG / "strings.json")["entity"]["sensor"]["state"]["state"]
        for option in defs.STATES:
            self.assertIn(option, state)

    def test_scan_button_name_has_its_placeholder(self) -> None:
        for path in [_PKG / "strings.json", *(_PKG / "translations").glob("*.json")]:
            name = _load(path)["entity"]["button"]["scan_to"]["name"]
            self.assertIn("{destination}", name, path.name)
        self.assertIn('Platform.BUTTON', (_PKG / "__init__.py").read_text(encoding="utf-8"))

    def test_problem_causes_are_translated_everywhere(self) -> None:
        for path in [_PKG / "strings.json", *(_PKG / "translations").glob("*.json")]:
            cause = _load(path)["entity"]["sensor"]["problem_cause"]
            self.assertIn("name", cause, path.name)
            for option in defs.PROBLEM_CAUSES:
                self.assertTrue(cause["state"].get(option), f"{path.name}: problem_cause.{option}")

    def test_config_flow_errors_are_translated(self) -> None:
        errors = _load(_PKG / "strings.json")["config"]["error"]
        for key in ("cannot_connect", "invalid_auth", "unknown"):
            self.assertIn(key, errors)

    def test_service_fields_agree_everywhere(self) -> None:
        """services.yaml, the translations and the voluptuous schema must list the same fields."""
        import re

        yaml_text = (_PKG / "services.yaml").read_text(encoding="utf-8")
        yaml_services: dict[str, set[str]] = {}
        for service, body in re.findall(r"^(\w+):\n(.*?)(?=^\w+:|\Z)", yaml_text, re.M | re.S):
            yaml_services[service] = set(re.findall(r"^    (\w+):\s*$", body, re.M))
        strings = _load(_PKG / "strings.json")
        code = (_PKG / "services.py").read_text(encoding="utf-8")
        schemas = {
            name.lower(): set(re.findall(r'vol\.(?:Optional|Required)\("(\w+)"', block))
            for name, block in re.findall(r"^(\w+)_SCHEMA = vol\.Schema\(\n(.*?)\n\)\n", code, re.M | re.S)
        }
        self.assertEqual(set(yaml_services), {"print_file", "scan"})
        self.assertEqual(set(schemas), set(yaml_services))
        self.assertEqual(set(strings["services"]), set(yaml_services))
        for service, fields in yaml_services.items():
            translated = strings["services"][service]["fields"]
            self.assertEqual(fields, set(translated), f"{service}: services.yaml vs translations")
            self.assertEqual(fields, schemas[service], f"{service}: services.yaml vs the schema in services.py")
            for field, texts in translated.items():
                self.assertIn("name", texts, f"{service}.{field}")
                self.assertIn("description", texts, f"{service}.{field}")
            self.assertIn("name", strings["services"][service])
            self.assertIn("description", strings["services"][service])

    def test_select_options_are_translated(self) -> None:
        import re

        yaml_text = (_PKG / "services.yaml").read_text(encoding="utf-8")
        selectors = _load(_PKG / "strings.json")["selector"]
        found = re.findall(r"translation_key: (\w+)\s+options:\n((?:[ ]+- \S+\n)+)", yaml_text)
        self.assertGreaterEqual(len(found), 7)  # color_mode, sides, orientation + four scan selectors
        for key, block in found:
            options = re.findall(r"- (\S+)", block)
            self.assertTrue(options, key)
            self.assertIn(key, selectors, f"no translation for the selector '{key}'")
            for option in options:
                self.assertIn(option, selectors[key]["options"], f"{key}:{option}")

    def test_scan_options_match_what_the_code_accepts(self) -> None:
        """The choices offered in the UI must be exactly the ones the scan code accepts."""
        import re

        escl = importlib.import_module("print_hub.escl")
        yaml_text = (_PKG / "services.yaml").read_text(encoding="utf-8")

        def options(key):
            return re.findall(r"- (\S+)", re.search(rf"translation_key: {key}\s+options:\n((?:[ ]+- \S+\n)+)", yaml_text).group(1))

        self.assertEqual(set(options("scan_color")), set(escl.COLOR_MODES))
        self.assertEqual(set(options("scan_format")), set(escl.FORMATS))
        self.assertEqual(set(options("scan_paper")), set(escl.PAPER_SIZES))
        self.assertEqual(set(options("scan_source")), set(escl.SOURCE_KEYS))
        self.assertEqual(set(escl.SOURCE_KEYS.values()), set(escl.SOURCES))

    def test_every_translation_key_is_valid_for_home_assistant(self) -> None:
        """hassfest only accepts [a-z0-9-_] (no leading or trailing - or _) as keys of selector options."""
        import re

        valid = re.compile(r"^[a-z0-9]+([a-z0-9_-]*[a-z0-9])?$")
        for path in [_PKG / "strings.json", *(_PKG / "translations").glob("*.json")]:
            selector = _load(path)["selector"]
            for name, block in selector.items():
                for option in block["options"]:
                    self.assertRegex(option, valid, f"{path.name}: selector.{name}.options.{option}")

    def test_service_exception_keys_exist(self) -> None:
        import re

        code = (_PKG / "services.py").read_text(encoding="utf-8")
        used = set(re.findall(r'translation_key="(\w+)"', code)) | set(re.findall(r'"(no_printer|several_printers)"', code))
        known = set(_load(_PKG / "strings.json")["exceptions"])
        self.assertTrue(used <= known, used - known)

    def test_manifest_lists_the_home_assistant_components_the_code_uses(self) -> None:
        """hassfest fails when the code imports a component the manifest does not depend on."""
        import re

        manifest = _load(_PKG / "manifest.json")
        declared = set(manifest.get("dependencies", [])) | set(manifest.get("after_dependencies", []))
        used = set()
        for path in _PKG.glob("*.py"):
            used |= set(re.findall(r"^\s*from homeassistant\.components\.(\w+)", path.read_text(encoding="utf-8"), re.M))
        # sensor, binary_sensor and button are platforms of this integration, not dependencies
        used -= {"sensor", "binary_sensor", "button"}
        self.assertTrue(used <= declared, f"add to manifest dependencies: {sorted(used - declared)}")

    def test_version_and_card_file_are_consistent(self) -> None:
        const = importlib.import_module("print_hub.const")
        self.assertEqual(_load(_PKG / "manifest.json")["version"], const.VERSION)
        card = _PKG / "frontend" / "print-hub-card.js"
        self.assertTrue(card.is_file())
        self.assertTrue(const.CARD_URL.endswith("/" + card.name))

    def test_all_python_files_parse(self) -> None:
        for f in _PKG.glob("*.py"):
            ast.parse(f.read_text(encoding="utf-8"), filename=str(f))


if __name__ == "__main__":
    unittest.main()
