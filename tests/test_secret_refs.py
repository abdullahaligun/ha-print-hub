"""Unit tests for file: secret references."""

from __future__ import annotations

import importlib
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
refs = importlib.import_module("print_hub.secret_refs")
dc = importlib.import_module("print_hub.destination_config")
flow = importlib.import_module("print_hub.scan_flow")

NOW = datetime(2026, 12, 2, 9, 0, 0)


class SecretFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = os.path.realpath(self._tmp.name)
        self.allowed = os.path.join(root, "secrets")
        self.other = os.path.join(root, "other")
        os.makedirs(self.allowed)
        os.makedirs(self.other)

    def is_allowed(self, path: str) -> bool:
        return os.path.commonpath([os.path.realpath(path), self.allowed]) == self.allowed

    def write(self, folder: str, name: str, data: bytes) -> str:
        p = os.path.join(folder, name)
        Path(p).write_bytes(data)
        return p

    def ref(self, path: str) -> str:
        return "file:" + path

    def test_reads_and_trims_the_final_line_break(self) -> None:
        for raw in (b"s3cret", b"s3cret\n", b"s3cret\r\n", b"s3cret\n\n"):
            p = self.write(self.allowed, "pw", raw)
            self.assertEqual(refs.read_secret_file(self.ref(p), self.is_allowed), "s3cret", raw)

    def test_inner_line_breaks_are_kept_for_keys(self) -> None:
        pem = b"-----BEGIN KEY-----\nabc\n-----END KEY-----\n"
        p = self.write(self.allowed, "key", pem)
        self.assertEqual(refs.read_secret_file(self.ref(p), self.is_allowed), pem.decode().rstrip("\n"))

    def test_spaces_inside_are_not_stripped(self) -> None:
        p = self.write(self.allowed, "pw", b" pass word \n")
        self.assertEqual(refs.read_secret_file(self.ref(p), self.is_allowed), " pass word ")

    def test_only_allowed_folders(self) -> None:
        p = self.write(self.other, "pw", b"x")
        with self.assertRaises(refs.SecretError) as ctx:
            refs.read_secret_file(self.ref(p), self.is_allowed)
        self.assertIn("not allowed", str(ctx.exception))

    def test_dotdot_cannot_escape(self) -> None:
        self.write(self.other, "pw", b"x")
        with self.assertRaises(refs.SecretError):
            refs.read_secret_file(self.ref(os.path.join(self.allowed, "..", "other", "pw")), self.is_allowed)

    def test_symlink_cannot_escape(self) -> None:
        target = self.write(self.other, "pw", b"x")
        link = os.path.join(self.allowed, "link")
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("this system does not let us create symlinks")
        with self.assertRaises(refs.SecretError):
            refs.read_secret_file(self.ref(link), self.is_allowed)

    def test_problem_files(self) -> None:
        cases = {
            "missing": (None, "not found"),
            "empty": (b"", "empty"),
            "newline-only": (b"\n\n", "empty"),
            "big": (b"x" * (refs.MAX_SECRET_BYTES + 1), "too large"),
            "binary": (b"\xff\xfe\x00\x01", "not text"),
        }
        for name, (data, expected) in cases.items():
            p = os.path.join(self.allowed, name)
            if data is not None:
                Path(p).write_bytes(data)
            with self.assertRaises(refs.SecretError, msg=name) as ctx:
                refs.read_secret_file(self.ref(p), self.is_allowed)
            self.assertIn(expected, str(ctx.exception), name)

    def test_a_directory_is_not_a_secret(self) -> None:
        with self.assertRaises(refs.SecretError):
            refs.read_secret_file(self.ref(self.allowed), self.is_allowed)

    def test_blank_path(self) -> None:
        for bad in ("file:", "file:   "):
            with self.assertRaises(refs.SecretError):
                refs.read_secret_file(bad, self.is_allowed)

    def test_errors_never_contain_the_secret(self) -> None:
        p = self.write(self.allowed, "bad", b"TOPSECRET\xff")
        with self.assertRaises(refs.SecretError) as ctx:
            refs.read_secret_file(self.ref(p), self.is_allowed)
        self.assertNotIn("TOPSECRET", str(ctx.exception))

    def test_resolve_passes_plain_values_through(self) -> None:
        for value in ("plain", "", None, 42, "myfile:x"):
            self.assertEqual(refs.resolve(value, self.is_allowed), value)
        self.assertTrue(refs.is_reference("file:/x"))
        self.assertFalse(refs.is_reference("File:/x"))
        self.assertFalse(refs.is_reference(None))

    def test_resolve_config_names_the_field(self) -> None:
        p = self.write(self.allowed, "pw", b"s3cret\n")
        out = refs.resolve_config({"host": "h", "password": self.ref(p), "private_key": "inline"}, self.is_allowed)
        self.assertEqual((out["password"], out["private_key"], out["host"]), ("s3cret", "inline", "h"))
        with self.assertRaises(refs.SecretError) as ctx:
            refs.resolve_config({"password": self.ref(os.path.join(self.allowed, "nope"))}, self.is_allowed)
        self.assertTrue(str(ctx.exception).startswith("password: "))

    def test_resolve_config_does_not_change_the_original(self) -> None:
        p = self.write(self.allowed, "pw", b"s3cret")
        original = {"password": self.ref(p)}
        refs.resolve_config(original, self.is_allowed)
        self.assertEqual(original["password"], self.ref(p))


class LazyDeliveryTests(unittest.TestCase):
    """A reference is read at send time, not when the delivery is built."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.realpath(self._tmp.name)

    def test_secret_is_read_only_when_the_delivery_runs(self) -> None:
        pw = Path(self.root, "pw")
        config = {"type": "sftp", "host": "h", "username": "u", "password": "file:" + str(pw)}
        delivery = dc.build_delivery(config, lambda p: True)  # file does not exist yet: building must not read it
        pw.write_bytes(b"s3cret\n")
        with mock.patch.object(flow, "sftp_upload") as up:
            up.return_value = importlib.import_module("print_hub.sftp_upload").SftpResult(["a.pdf"], "SHA256:x")
            delivery.run([b"p"], "pdf", NOW)
        self.assertEqual(up.call_args.args[0].password, "s3cret")

    def test_a_changed_secret_file_is_picked_up_next_time(self) -> None:
        pw = Path(self.root, "pw")
        pw.write_bytes(b"one")
        config = {"type": "ftp", "host": "h", "username": "u", "password": "file:" + str(pw)}
        delivery = dc.build_delivery(config, lambda p: True)
        seen = []
        with mock.patch.object(flow, "ftp_upload", side_effect=lambda s, f: seen.append(s.password) or ["a.pdf"]):
            delivery.run([b"p"], "pdf", NOW)
            pw.write_bytes(b"two")  # rotated by the vault tool
            delivery.run([b"p"], "pdf", NOW)
        self.assertEqual(seen, ["one", "two"])

    def test_missing_file_fails_the_delivery_with_a_user_message_not_the_scan(self) -> None:
        import asyncio

        bad = dc.build_delivery({"type": "ftp", "host": "h", "password": "file:/not/there"}, lambda p: False)
        good = flow.Delivery("folder", lambda pages, ext, now: "done")

        class Scanner:
            async def get_capabilities(self):
                return importlib.import_module("print_hub.escl").parse_capabilities(
                    (Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "escl-capabilities.xml").read_bytes()
                )

            async def scan(self, settings, max_pages=1):
                return [b"%PDF"]

        async def run_blocking(func, *args):
            return func(*args)

        report = asyncio.run(flow.run_scan(Scanner(), [bad, good], run_blocking, now=NOW))
        self.assertEqual([r.ok for r in report.results], [False, True])
        self.assertIn("password:", report.results[0].detail)
        self.assertNotIn("unexpected", report.results[0].detail)

    def test_references_are_valid_destination_input_and_visible_in_redact(self) -> None:
        config = {"type": "sftp", "host": "h", "username": "u", "password": "file:/run/secrets/x"}
        self.assertEqual(dc.validate_destination(config), {})
        self.assertEqual(dc.redact(config)["password"], "file:/run/secrets/x")
        self.assertEqual(dc.redact({**config, "password": "plain"})["password"], "***")


if __name__ == "__main__":
    unittest.main()
