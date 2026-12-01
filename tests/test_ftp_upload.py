"""Unit tests for the FTP/FTPS upload, with mocked ftplib."""

from __future__ import annotations

import ftplib
import importlib
import ssl
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
up = importlib.import_module("print_hub.ftp_upload")

FILES = [("scan.pdf", b"%PDF-1")]


def settings(**kwargs):
    return up.FtpSettings(host="ftp.example", username="u", password="s3cret", **kwargs)


def not_found(*_a, **_k):
    raise ftplib.error_perm("550 no such file")


class UploadTests(unittest.TestCase):
    def test_ftps_flow(self) -> None:
        with mock.patch("ftplib.FTP_TLS") as tls:
            ftp = tls.return_value
            ftp.size.side_effect = not_found
            used = up.upload(settings(directory="scans/home"), FILES)
        self.assertEqual(used, ["scan.pdf"])
        ftp.connect.assert_called_once_with("ftp.example", 21)
        ftp.login.assert_called_once_with("u", "s3cret")
        ftp.prot_p.assert_called_once()
        ftp.cwd.assert_called_once_with("scans/home")
        self.assertEqual(ftp.storbinary.call_args.args[0], "STOR scan.pdf")
        self.assertEqual(ftp.storbinary.call_args.args[1].read(), b"%PDF-1")

    def test_certificate_is_verified_by_default_and_can_be_relaxed(self) -> None:
        with mock.patch("ftplib.FTP_TLS") as tls:
            tls.return_value.size.side_effect = not_found
            up.upload(settings(), FILES)
        ctx = tls.call_args.kwargs["context"]
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        with mock.patch("ftplib.FTP_TLS") as tls:
            tls.return_value.size.side_effect = not_found
            up.upload(settings(verify_tls=False), FILES)
        self.assertEqual(tls.call_args.kwargs["context"].verify_mode, ssl.CERT_NONE)

    def test_plain_ftp_is_refused_unless_allowed(self) -> None:
        with mock.patch("ftplib.FTP") as plain, mock.patch("ftplib.FTP_TLS") as tls:
            with self.assertRaises(up.UploadError) as ctx:
                up.upload(settings(security="none"), FILES)
        self.assertIn("unencrypted", str(ctx.exception))
        plain.assert_not_called()
        tls.assert_not_called()

    def test_plain_ftp_when_explicitly_allowed(self) -> None:
        with mock.patch("ftplib.FTP") as plain:
            ftp = plain.return_value
            ftp.size.side_effect = not_found
            up.upload(settings(security="none", allow_insecure=True), FILES)
        ftp.prot_p.assert_not_called()
        ftp.storbinary.assert_called_once()

    def test_existing_files_are_not_overwritten(self) -> None:
        with mock.patch("ftplib.FTP_TLS") as tls:
            ftp = tls.return_value
            taken = {"scan.pdf", "scan-1.pdf"}

            def size(name):
                if name in taken:
                    return 10
                raise ftplib.error_perm("550 no such file")

            ftp.size.side_effect = size
            used = up.upload(settings(), FILES)
        self.assertEqual(used, ["scan-2.pdf"])
        self.assertEqual(ftp.storbinary.call_args.args[0], "STOR scan-2.pdf")

    def test_several_files_in_order(self) -> None:
        with mock.patch("ftplib.FTP_TLS") as tls:
            tls.return_value.size.side_effect = not_found
            used = up.upload(settings(), [("a.pdf", b"1"), ("b.pdf", b"2")])
        self.assertEqual(used, ["a.pdf", "b.pdf"])

    def test_hostile_file_names_are_cleaned(self) -> None:
        with mock.patch("ftplib.FTP_TLS") as tls:
            tls.return_value.size.side_effect = not_found
            used = up.upload(settings(), [("../../etc/passwd\r\nDELE x", b"1")])
        self.assertNotIn("/", used[0])
        self.assertNotIn("\n", used[0])
        self.assertNotIn("..", used[0])

    def test_remote_directory_checks(self) -> None:
        for bad in ("../x", "a/../b", "a\\..\\b", "dir\r\nDELE x", "dir\x00"):
            with self.assertRaises(up.UploadError, msg=repr(bad)):
                up.check_directory(bad)
        self.assertEqual(up.check_directory(" /scans/2026 "), "/scans/2026")
        self.assertEqual(up.check_directory(""), "")

    def test_error_mapping_without_the_password(self) -> None:
        cases = {
            "530 Login incorrect s3cret": "user name or password",
            "550 Permission denied": "refused the folder",
        }
        for text, expected in cases.items():
            with mock.patch("ftplib.FTP_TLS") as tls:
                tls.return_value.login.side_effect = ftplib.error_perm(text)
                with self.assertRaises(up.UploadError) as ctx:
                    up.upload(settings(), FILES)
            self.assertIn(expected, str(ctx.exception))
            self.assertNotIn("s3cret", str(ctx.exception))

    def test_connection_failure(self) -> None:
        with mock.patch("ftplib.FTP_TLS") as tls:
            tls.return_value.connect.side_effect = ConnectionRefusedError("refused")
            with self.assertRaises(up.UploadError) as ctx:
                up.upload(settings(), FILES)
        self.assertIn("could not upload", str(ctx.exception))

    def test_bad_input(self) -> None:
        with self.assertRaises(up.UploadError):
            up.upload(settings(), [])
        with self.assertRaises(up.UploadError):
            up.upload(settings(security="carrier-pigeon"), FILES)
        with self.assertRaises(up.UploadError):
            up.upload(up.FtpSettings(host="  "), FILES)
        with self.assertRaises(up.UploadError):
            up.upload(settings(), [("***", b"x")])

    def test_repr_hides_the_password(self) -> None:
        self.assertNotIn("s3cret", repr(settings()))
        self.assertNotIn("s3cret", str(settings()))


if __name__ == "__main__":
    unittest.main()
