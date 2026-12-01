"""Unit tests for stored scan destinations."""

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
dc = importlib.import_module("print_hub.destination_config")

FOLDER = {"type": "folder", "folder": "/media/scans"}
EMAIL = {"type": "email", "host": "mail.example", "sender": "home@example.com", "recipients": "me@example.com, you@example.org", "password": "s3cret", "username": "u"}
FTP = {"type": "ftp", "host": "ftp.example", "username": "u", "password": "s3cret", "directory": "/in"}
SFTP = {"type": "sftp", "host": "sftp.example", "username": "u", "password": "s3cret"}


def allow(_path: str) -> bool:
    return True


class ValidateTests(unittest.TestCase):
    def test_good_destinations(self) -> None:
        for config in (FOLDER, EMAIL, FTP, SFTP):
            self.assertEqual(dc.validate_destination(config), {}, config["type"])

    def test_type(self) -> None:
        self.assertEqual(dc.validate_destination({}), {"type": "invalid_type"})
        self.assertEqual(dc.validate_destination({"type": "carrier-pigeon"}), {"type": "invalid_type"})

    def test_folder_needs_a_path(self) -> None:
        self.assertEqual(dc.validate_destination({"type": "folder", "folder": "  "}), {"folder": "required"})

    def test_host_and_port(self) -> None:
        for kind in ("email", "ftp", "sftp"):
            self.assertEqual(dc.validate_destination({"type": kind, **{k: v for k, v in {"sender": "a@b.co", "recipients": "c@d.co", "username": "u", "password": "p"}.items()}})["host"], "required")
        for bad in (0, 70000, "abc", None):
            config = {**SFTP, "port": bad}
            self.assertEqual(dc.validate_destination(config).get("port"), "invalid_port", bad)
        self.assertEqual(dc.validate_destination({**SFTP, "port": "2222"}), {})  # numbers typed in forms arrive as text

    def test_email_rules(self) -> None:
        self.assertEqual(dc.validate_destination({**EMAIL, "sender": "nope"})["sender"], "invalid_address")
        self.assertEqual(dc.validate_destination({**EMAIL, "recipients": ""})["recipients"], "required")
        self.assertEqual(dc.validate_destination({**EMAIL, "recipients": "ok@example.com, broken"})["recipients"], "invalid_address")
        self.assertEqual(dc.validate_destination({**EMAIL, "recipients": [f"u{i}@example.com" for i in range(11)]})["recipients"], "invalid_address")
        self.assertEqual(dc.validate_destination({**EMAIL, "security": "carrier-pigeon"})["security"], "invalid_security")

    def test_plain_ftp_needs_the_explicit_flag(self) -> None:
        plain = {**FTP, "security": "none"}
        self.assertEqual(dc.validate_destination(plain), {"security": "insecure_not_allowed"})
        self.assertEqual(dc.validate_destination({**plain, "allow_insecure": True}), {})
        self.assertEqual(dc.validate_destination({**FTP, "security": "tls-maybe"}), {"security": "invalid_security"})

    def test_sftp_needs_a_user_and_a_secret(self) -> None:
        self.assertEqual(dc.validate_destination({**SFTP, "username": ""})["username"], "required")
        self.assertEqual(dc.validate_destination({"type": "sftp", "host": "h", "username": "u"})["password"], "password_or_key_required")
        self.assertEqual(dc.validate_destination({"type": "sftp", "host": "h", "username": "u", "private_key": "PEM"}), {})

    def test_names(self) -> None:
        for good in ("Home mail", "NAS-2", "a_b"):
            self.assertTrue(dc.valid_destination_name(good), good)
        for bad in ("", " lead", "trail ", "a/b", "x" * 41, "tab\tname", "<script>"):
            self.assertFalse(dc.valid_destination_name(bad), repr(bad))


class BuildTests(unittest.TestCase):
    def test_each_type_builds_the_right_delivery(self) -> None:
        kinds = {c["type"]: dc.build_delivery(c, allow).kind for c in (FOLDER, EMAIL, FTP, SFTP)}
        self.assertEqual(kinds, {"folder": "folder", "email": "email", "ftp": "ftp", "sftp": "sftp"})

    def test_invalid_destination_is_refused_with_the_reasons(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            dc.build_delivery({"type": "ftp", "host": "", "security": "none"}, allow)
        self.assertIn("host (required)", str(ctx.exception))
        self.assertIn("insecure_not_allowed", str(ctx.exception))

    def test_email_settings_are_carried_over(self) -> None:
        captured = {}

        def fake_email(settings, recipients, subject, body):
            captured.update(settings=settings, recipients=recipients, subject=subject)
            return "delivery"

        original = dc.email_delivery
        dc.email_delivery = fake_email
        try:
            dc.build_delivery({**EMAIL, "subject": "Scanned", "security": "ssl", "port": "465", "verify_tls": False}, allow)
        finally:
            dc.email_delivery = original
        s = captured["settings"]
        self.assertEqual((s.host, s.port, s.security, s.verify_tls, s.sender), ("mail.example", 465, "ssl", False, "home@example.com"))
        self.assertEqual(captured["recipients"], ["me@example.com", "you@example.org"])
        self.assertEqual(captured["subject"], "Scanned")

    def test_sftp_fingerprint_callback_is_passed_on(self) -> None:
        captured = {}
        original = dc.sftp_delivery
        dc.sftp_delivery = lambda settings, name, cb: captured.update(settings=settings, cb=cb) or "delivery"
        try:
            callback = lambda fp: None  # noqa: E731
            dc.build_delivery({**SFTP, "host_key_fingerprint": "SHA256:abc", "trust_on_first_use": True}, allow, callback)
        finally:
            dc.sftp_delivery = original
        self.assertIs(captured["cb"], callback)
        self.assertEqual(captured["settings"].host_key_fingerprint, "SHA256:abc")
        self.assertTrue(captured["settings"].trust_on_first_use)

    def test_ftp_defaults_to_the_secure_mode(self) -> None:
        captured = {}
        original = dc.ftp_delivery
        dc.ftp_delivery = lambda settings, name: captured.update(settings=settings) or "delivery"
        try:
            dc.build_delivery(FTP, allow)
        finally:
            dc.ftp_delivery = original
        self.assertEqual(captured["settings"].security, "ftps")
        self.assertTrue(captured["settings"].verify_tls)
        self.assertFalse(captured["settings"].allow_insecure)


class RedactTests(unittest.TestCase):
    def test_secrets_are_hidden_and_the_rest_kept(self) -> None:
        shown = dc.redact({**SFTP, "private_key": "PEM", "key_passphrase": "pp"})
        self.assertEqual((shown["password"], shown["private_key"], shown["key_passphrase"]), ("***", "***", "***"))
        self.assertEqual(shown["host"], "sftp.example")

    def test_empty_secrets_stay_empty_and_the_original_is_untouched(self) -> None:
        original = {"type": "ftp", "password": ""}
        self.assertEqual(dc.redact(original)["password"], "")
        original2 = dict(FTP)
        dc.redact(original2)
        self.assertEqual(original2["password"], "s3cret")


if __name__ == "__main__":
    unittest.main()
