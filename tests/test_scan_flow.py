"""Unit tests for the scan flow with a fake scanner and fake destinations."""

from __future__ import annotations

import asyncio
import importlib
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
_PKG = _ROOT / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
escl = importlib.import_module("print_hub.escl")
flow = importlib.import_module("print_hub.scan_flow")
mailer = importlib.import_module("print_hub.mailer")
ftp_mod = importlib.import_module("print_hub.ftp_upload")
sftp_mod = importlib.import_module("print_hub.sftp_upload")

CAPS = escl.parse_capabilities((_ROOT / "tests" / "fixtures" / "escl-capabilities.xml").read_bytes())
NOW = datetime(2026, 12, 2, 9, 5, 7)


class FakeScanner:
    def __init__(self, pages=(b"%PDF-page",)) -> None:
        self.pages = list(pages)
        self.settings: bytes | None = None
        self.max_pages: int | None = None
        self.scans = 0

    async def get_capabilities(self):
        return CAPS

    async def scan(self, settings: bytes, max_pages: int = 1):
        self.scans += 1
        self.settings, self.max_pages = settings, max_pages
        return self.pages


async def run_blocking(func, *args):
    return func(*args)


def go(scanner, deliveries, **kwargs):
    return asyncio.run(flow.run_scan(scanner, deliveries, run_blocking, now=NOW, **kwargs))


def ok(kind="x", seen=None):
    def run(pages, extension, now):
        if seen is not None:
            seen.append((pages, extension, now))
        return "done"

    return flow.Delivery(kind, run)


def boom(kind="bad", error=None):
    def run(pages, extension, now):
        raise error or mailer.MailError("server down")

    return flow.Delivery(kind, run)


class RunScanTests(unittest.TestCase):
    def test_scan_and_deliver(self) -> None:
        scanner, seen = FakeScanner(), []
        report = go(scanner, [ok("folder", seen)])
        self.assertEqual(report.pages, 1)
        self.assertTrue(report.delivered)
        self.assertEqual(seen[0], ([b"%PDF-page"], "pdf", NOW))

    def test_options_reach_the_scanner_settings(self) -> None:
        scanner = FakeScanner()
        go(scanner, [ok()], color="grayscale", resolution=600, document_format="jpeg", paper="a5", max_pages=3)
        xml = scanner.settings.decode()
        self.assertIn("Grayscale8", xml)
        self.assertIn("<scan:XResolution>600<", xml)
        self.assertIn("image/jpeg", xml)
        self.assertEqual(scanner.max_pages, 3)

    def test_jpeg_extension(self) -> None:
        seen = []
        go(FakeScanner((b"\xff\xd8\xff",)), [ok("f", seen)], document_format="jpeg")
        self.assertEqual(seen[0][1], "jpg")

    def test_wrong_options_stop_before_scanning(self) -> None:
        scanner = FakeScanner()
        with self.assertRaises(escl.EsclError):
            go(scanner, [ok()], resolution=250)
        self.assertEqual(scanner.scans, 0)

    def test_needs_a_destination(self) -> None:
        scanner = FakeScanner()
        with self.assertRaises(ValueError):
            go(scanner, [])
        self.assertEqual(scanner.scans, 0)
        with self.assertRaises(ValueError):
            go(scanner, [ok()], max_pages=0)

    def test_one_failing_destination_does_not_lose_the_scan(self) -> None:
        seen = []
        report = go(FakeScanner(), [boom("email"), ok("folder", seen)])
        self.assertEqual([(r.kind, r.ok) for r in report.results], [("email", False), ("folder", True)])
        self.assertEqual(report.results[0].detail, "server down")
        self.assertEqual(len(seen), 1)

    def test_every_destination_failing_raises_with_the_report(self) -> None:
        with self.assertRaises(flow.ScanDeliveryError) as ctx:
            go(FakeScanner(), [boom("email"), boom("ftp", ftp_mod.UploadError("refused"))])
        self.assertIn("email: server down", str(ctx.exception))
        self.assertIn("ftp: refused", str(ctx.exception))
        self.assertEqual(len(ctx.exception.report.results), 2)

    def test_unexpected_error_is_reported_without_details(self) -> None:
        report = go(FakeScanner(), [boom("odd", RuntimeError("secret detail")), ok()])
        self.assertEqual(report.results[0].detail, "unexpected error: RuntimeError")


class DeliveryTests(unittest.TestCase):
    PAGES = [b"p1", b"p2"]

    def test_folder_delivery_saves_numbered_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            d = flow.folder_delivery(root, lambda p: True, name="Invoice")
            self.assertEqual(d.run(self.PAGES, "pdf", NOW), "saved 2 file(s)")
            self.assertEqual(sorted(os.listdir(root)), ["Invoice-1.pdf", "Invoice-2.pdf"])

    def test_folder_delivery_refuses_a_folder_that_is_not_allowed(self) -> None:
        d = flow.folder_delivery("/somewhere", lambda p: False)
        with self.assertRaises(flow.DestinationError):
            d.run(self.PAGES, "pdf", NOW)

    def test_email_delivery_attaches_every_page(self) -> None:
        settings = mailer.SmtpSettings(host="mail", sender="home@example.com")
        d = flow.email_delivery(settings, ["me@example.com"], subject="Scan")
        with mock.patch.object(flow, "send_message") as send:
            self.assertEqual(d.run(self.PAGES, "pdf", NOW), "sent to 1 recipient(s)")
        message = send.call_args.args[1]
        names = [p.get_filename() for p in message.iter_attachments()]
        self.assertEqual(names, ["scan-20261202-090507-1.pdf", "scan-20261202-090507-2.pdf"])
        self.assertEqual(list(message.iter_attachments())[0].get_content_type(), "application/pdf")

    def test_ftp_delivery_passes_named_files(self) -> None:
        d = flow.ftp_delivery(ftp_mod.FtpSettings(host="h"), name="doc")
        with mock.patch.object(flow, "ftp_upload", return_value=["doc-1.pdf", "doc-2.pdf"]) as up:
            self.assertEqual(d.run(self.PAGES, "pdf", NOW), "uploaded 2 file(s)")
        self.assertEqual(up.call_args.args[1], [("doc-1.pdf", b"p1"), ("doc-2.pdf", b"p2")])

    def test_sftp_delivery_reports_the_host_fingerprint(self) -> None:
        saved = []
        d = flow.sftp_delivery(sftp_mod.SftpSettings(host="h", username="u", password="p"), name="doc", on_fingerprint=saved.append)
        result = sftp_mod.SftpResult(["doc.pdf"], "SHA256:abc")
        with mock.patch.object(flow, "sftp_upload", return_value=result) as up:
            self.assertEqual(d.run([b"only"], "pdf", NOW), "uploaded 1 file(s)")
        self.assertEqual(up.call_args.args[1], [("doc.pdf", b"only")])
        self.assertEqual(saved, ["SHA256:abc"])


if __name__ == "__main__":
    unittest.main()
