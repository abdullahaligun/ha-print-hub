"""Unit tests for the options screen logic."""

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
ol = importlib.import_module("print_hub.options_logic")
dc = importlib.import_module("print_hub.destination_config")


class SpecTests(unittest.TestCase):
    def test_every_type_has_a_spec_and_the_destination_types_agree(self) -> None:
        self.assertEqual(set(ol.FIELD_SPECS), set(dc.DESTINATION_TYPES))

    def test_no_duplicate_fields_and_sensible_defaults(self) -> None:
        for kind, specs in ol.FIELD_SPECS.items():
            names = [f for f, *_ in specs]
            self.assertEqual(len(names), len(set(names)), kind)
            for field, ftype, required, default in specs:
                if ftype == "int":
                    self.assertIsInstance(default, int, f"{kind}.{field}")
                if ftype == "bool":
                    self.assertIsInstance(default, bool, f"{kind}.{field}")
                if ftype.startswith("select:"):
                    self.assertIn(default, ol.select_options(ftype), f"{kind}.{field}")

    def test_a_form_filled_with_defaults_plus_required_values_is_valid(self) -> None:
        values = {
            "folder": {"folder": "/media/scans"},
            "email": {"host": "mail.example", "sender": "home@example.com", "recipients": "me@example.com"},
            "ftp": {"host": "ftp.example"},
            "sftp": {"host": "sftp.example", "username": "u", "password": "p"},
        }
        for kind, extra in values.items():
            form = {f: d for f, ftype, req, d in ol.FIELD_SPECS[kind]}
            form.update(extra)
            config, errors = ol.prepare(kind, form)
            self.assertEqual(errors, {}, kind)
            self.assertEqual(config["type"], kind)

    def test_spec_fields_are_all_understood_by_the_destination_builder(self) -> None:
        """Every field name in a spec must be one build_delivery actually reads."""
        import re

        source = (_PKG / "destination_config.py").read_text(encoding="utf-8")
        for kind, specs in ol.FIELD_SPECS.items():
            for field, *_ in specs:
                self.assertRegex(source, rf'["\']{field}["\']', f"{kind}.{field} is not used by destination_config")

    def test_field_name_list_has_no_duplicates(self) -> None:
        names = ol.all_field_names()
        self.assertEqual(len(names), len(set(names)))
        self.assertIn("password", names)


class PrepareTests(unittest.TestCase):
    def test_blank_values_are_dropped_and_text_is_trimmed(self) -> None:
        config, errors = ol.prepare("sftp", {"host": "  h  ", "username": "u", "password": "p", "directory": "   ", "port": 22})
        self.assertEqual(errors, {})
        self.assertEqual(config["host"], "h")
        self.assertNotIn("directory", config)

    def test_unknown_fields_are_ignored(self) -> None:
        config, _ = ol.prepare("folder", {"folder": "/x", "evil": "1", "host": "h"})
        self.assertEqual(config, {"type": "folder", "folder": "/x"})

    def test_errors_are_reported_per_field(self) -> None:
        _, errors = ol.prepare("email", {"host": "", "sender": "nope", "recipients": ""})
        self.assertEqual(errors, {"host": "required", "sender": "invalid_address", "recipients": "required"})

    def test_unknown_type(self) -> None:
        self.assertEqual(ol.prepare("carrier-pigeon", {})[1], {"base": "invalid_type"})

    def test_a_blank_secret_keeps_the_old_one_when_editing(self) -> None:
        existing = {"type": "sftp", "host": "h", "username": "u", "password": "old", "private_key": "PEM"}
        config, errors = ol.prepare("sftp", {"host": "h2", "username": "u", "password": "", "private_key": ""}, existing)
        self.assertEqual(errors, {})
        self.assertEqual((config["host"], config["password"], config["private_key"]), ("h2", "old", "PEM"))

    def test_a_new_secret_replaces_the_old_one(self) -> None:
        existing = {"type": "ftp", "host": "h", "password": "old"}
        config, _ = ol.prepare("ftp", {"host": "h", "password": "new"}, existing)
        self.assertEqual(config["password"], "new")

    def test_without_an_existing_destination_blank_secrets_stay_empty(self) -> None:
        config, _ = ol.prepare("ftp", {"host": "h", "password": ""})
        self.assertNotIn("password", config)

    def test_file_reference_secret_is_kept_as_typed(self) -> None:
        config, errors = ol.prepare("sftp", {"host": "h", "username": "u", "password": "file:/run/secrets/x\n"})
        self.assertEqual(errors, {})
        self.assertEqual(config["password"], "file:/run/secrets/x")

    def test_secret_surrounding_spaces_are_kept(self) -> None:
        config, _ = ol.prepare("ftp", {"host": "h", "password": " pass word "})
        self.assertEqual(config["password"], " pass word ")


class ListTests(unittest.TestCase):
    def test_add_update_remove_never_change_the_original(self) -> None:
        start = {"A": {"type": "folder", "folder": "/a"}}
        added = ol.add_destination(start, "B", {"type": "folder", "folder": "/b"})
        self.assertEqual(sorted(added), ["A", "B"])
        self.assertEqual(sorted(start), ["A"])
        updated = ol.update_destination(added, "B", {"type": "folder", "folder": "/b2"})
        self.assertEqual(updated["B"]["folder"], "/b2")
        self.assertEqual(added["B"]["folder"], "/b")
        removed = ol.remove_destination(updated, "A")
        self.assertEqual(sorted(removed), ["B"])
        self.assertEqual(sorted(updated), ["A", "B"])

    def test_name_rules(self) -> None:
        for bad in ("", "  ", "a/b", "x" * 41, "<b>"):
            with self.assertRaises(ValueError) as ctx:
                ol.add_destination({}, bad, {"type": "folder", "folder": "/a"})
            self.assertEqual(str(ctx.exception), "name_invalid")
        with self.assertRaises(ValueError) as ctx:
            ol.add_destination({"A": {}}, "A", {})
        self.assertEqual(str(ctx.exception), "name_exists")
        self.assertEqual(sorted(ol.add_destination({}, " Home mail ", {"type": "folder", "folder": "/a"})), ["Home mail"])

    def test_missing_names(self) -> None:
        for call in (lambda: ol.update_destination({}, "A", {}), lambda: ol.remove_destination({}, "A")):
            with self.assertRaises(ValueError) as ctx:
                call()
            self.assertEqual(str(ctx.exception), "not_found")

    def test_get_destinations_is_a_copy_and_tolerates_missing_options(self) -> None:
        options = {"destinations": {"A": {"type": "folder", "folder": "/a"}}}
        got = ol.get_destinations(options)
        got["A"]["folder"] = "/changed"
        self.assertEqual(options["destinations"]["A"]["folder"], "/a")
        self.assertEqual(ol.get_destinations({}), {})
        self.assertEqual(ol.get_destinations({"destinations": None}), {})


class SettingsTests(unittest.TestCase):
    def test_defaults_when_nothing_is_saved(self) -> None:
        self.assertEqual(ol.settings_values({}), {"print_admin_only": False, "scan_port": 443, "scan_ssl": True})

    def test_saved_values_win(self) -> None:
        got = ol.settings_values({"print_admin_only": True, "scan_port": 80, "scan_ssl": False, "destinations": {}})
        self.assertEqual(got, {"print_admin_only": True, "scan_port": 80, "scan_ssl": False})

    def test_prepare_valid(self) -> None:
        values, errors = ol.prepare_settings({"print_admin_only": True, "scan_port": "8080", "scan_ssl": False})
        self.assertEqual(errors, {})
        self.assertEqual(values, {"print_admin_only": True, "scan_port": 8080, "scan_ssl": False})

    def test_prepare_bad_ports(self) -> None:
        for bad in (0, 65536, -1, "abc", None, "1.5"):
            _, errors = ol.prepare_settings({"scan_port": bad})
            self.assertEqual(errors, {"scan_port": "invalid_port"}, bad)

    def test_the_option_keys_are_the_ones_the_code_reads(self) -> None:
        """The view and the scan service read these exact keys; a typo would silently do nothing."""
        view = (_PKG / "view.py").read_text(encoding="utf-8")
        services = (_PKG / "services.py").read_text(encoding="utf-8")
        self.assertIn("OPTION_ADMIN_ONLY", view)
        self.assertIn("OPTION_SCAN_PORT", services)
        self.assertIn("OPTION_SCAN_SSL", services)
        const = importlib.import_module("print_hub.const")
        self.assertEqual(set(ol.SETTINGS_DEFAULTS), {const.OPTION_ADMIN_ONLY, const.OPTION_SCAN_PORT, const.OPTION_SCAN_SSL})


class FingerprintTests(unittest.TestCase):
    SFTP = {"type": "sftp", "host": "h", "username": "u", "password": "p", "trust_on_first_use": True}

    def test_first_fingerprint_is_pinned_and_trust_on_first_use_is_switched_off(self) -> None:
        start = {"NAS": dict(self.SFTP), "Other": {"type": "folder", "folder": "/a"}}
        updated = ol.with_fingerprint(start, "NAS", "SHA256:abc")
        self.assertEqual(updated["NAS"]["host_key_fingerprint"], "SHA256:abc")
        self.assertFalse(updated["NAS"]["trust_on_first_use"])
        self.assertEqual(updated["Other"], start["Other"])
        self.assertNotIn("host_key_fingerprint", start["NAS"])  # the original is untouched

    def test_an_existing_fingerprint_is_never_overwritten(self) -> None:
        start = {"NAS": {**self.SFTP, "host_key_fingerprint": "SHA256:old"}}
        self.assertIsNone(ol.with_fingerprint(start, "NAS", "SHA256:new"))

    def test_other_cases_change_nothing(self) -> None:
        folder = {"A": {"type": "folder", "folder": "/a"}}
        self.assertIsNone(ol.with_fingerprint(folder, "A", "SHA256:x"))
        self.assertIsNone(ol.with_fingerprint({}, "Gone", "SHA256:x"))
        self.assertIsNone(ol.with_fingerprint({"NAS": dict(self.SFTP)}, "NAS", ""))


class DisplayTests(unittest.TestCase):
    def test_form_defaults_hide_secrets_but_keep_file_references(self) -> None:
        shown = ol.form_defaults({"type": "sftp", "host": "h", "password": "s3cret", "private_key": "file:/run/key", "key_passphrase": "pp"})
        self.assertNotIn("password", shown)
        self.assertNotIn("key_passphrase", shown)
        self.assertEqual(shown["private_key"], "file:/run/key")
        self.assertEqual(shown["host"], "h")

    def test_summary_never_contains_secrets(self) -> None:
        text = ol.summary("NAS", {"type": "sftp", "host": "nas.example", "port": 22, "password": "s3cret", "private_key": "PEM"})
        self.assertEqual(text, "NAS (sftp → nas.example:22)")
        self.assertNotIn("s3cret", text)
        self.assertEqual(ol.summary("Dir", {"type": "folder", "folder": "/media/scans"}), "Dir (folder → /media/scans)")
        self.assertIn("me@example.com", ol.summary("Mail", {"type": "email", "recipients": "me@example.com"}))


if __name__ == "__main__":
    unittest.main()
