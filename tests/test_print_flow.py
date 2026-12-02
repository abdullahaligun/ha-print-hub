"""Unit tests for the end-to-end print flow, with a fake client."""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import io
import sys
import types
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
client_mod = importlib.import_module("print_hub.client")
flow = importlib.import_module("print_hub.print_flow")

HAVE_LIBS = importlib.util.find_spec("PIL") is not None and importlib.util.find_spec("pypdfium2") is not None
THIS_PRINTER = ("image/jpeg", "image/urf", "image/pwg-raster", "application/PCLm")
JPEG = b"\xff\xd8\xff\xe0 fake jpeg"


class FakeClient:
    def __init__(self, fail_on: int | None = None) -> None:
        self.calls: list[dict] = []
        self.fail_on = fail_on

    async def print_document(self, document: bytes, fmt: str, **kwargs: object):
        self.calls.append({"document": document, "format": fmt, **kwargs})
        if self.fail_on == len(self.calls):
            raise client_mod.PrintHubResponseError("rejected", status=0x040A)
        return client_mod.PrintJob(len(self.calls), "pending", (), "")


async def run_blocking(func, *args):
    return func(*args)


def go(c: FakeClient, data: bytes, supported=THIS_PRINTER, **kwargs):
    return asyncio.run(flow.print_bytes(c, data, supported, run_blocking, **kwargs))


class DirectTests(unittest.TestCase):
    def test_jpeg_is_sent_as_is_with_copies_on_one_job(self) -> None:
        c = FakeClient()
        jobs = go(c, JPEG, copies=3, job_name="Photo", sides="one-sided")
        self.assertEqual(len(jobs), 1)
        call = c.calls[0]
        self.assertEqual((call["document"], call["format"], call["copies"]), (JPEG, "image/jpeg", 3))
        self.assertEqual((call["job_name"], call["sides"]), ("Photo", "one-sided"))

    def test_pdf_goes_direct_when_the_printer_takes_pdf(self) -> None:
        c = FakeClient()
        go(c, b"%PDF-1.7 body", supported=("application/pdf",), copies=2)
        self.assertEqual((c.calls[0]["format"], c.calls[0]["copies"]), ("application/pdf", 2))

    def test_options_are_passed_through(self) -> None:
        c = FakeClient()
        go(c, JPEG, color_mode="monochrome", orientation="landscape")
        self.assertEqual((c.calls[0]["color_mode"], c.calls[0]["orientation"]), ("monochrome", "landscape"))


class ErrorTests(unittest.TestCase):
    def test_unrecognised_file(self) -> None:
        c = FakeClient()
        with self.assertRaises(flow.PrintFileError):
            go(c, b"just some text")
        self.assertEqual(c.calls, [])

    def test_printer_without_a_usable_format(self) -> None:
        with self.assertRaises(flow.PrintFileError):
            go(FakeClient(), b"%PDF-1.7 body", supported=("image/urf",))

    def test_printer_errors_are_not_swallowed(self) -> None:
        with self.assertRaises(client_mod.PrintHubResponseError):
            go(FakeClient(fail_on=1), JPEG)

    def test_conversion_failure_becomes_a_user_message(self) -> None:
        if not HAVE_LIBS:
            self.skipTest("Pillow and pypdfium2 are not installed")
        with self.assertRaises(flow.PrintFileError):
            go(FakeClient(), b"%PDF-1.4 broken")


@unittest.skipUnless(HAVE_LIBS, "Pillow and pypdfium2 are not installed")
class ConvertingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PIL import Image

        cls.Image = Image

    def _pdf(self, pages: int) -> bytes:
        imgs = [self.Image.new("RGB", (100, 60), (200, 40 * (i + 1), 50)) for i in range(pages)]
        out = io.BytesIO()
        imgs[0].save(out, format="PDF", save_all=True, append_images=imgs[1:], resolution=72)
        return out.getvalue()

    def _png(self) -> bytes:
        out = io.BytesIO()
        self.Image.new("RGB", (30, 30), (1, 2, 3)).save(out, format="PNG")
        return out.getvalue()

    def test_png_is_converted_to_one_jpeg_job(self) -> None:
        c = FakeClient()
        jobs = go(c, self._png(), copies=2)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(c.calls[0]["format"], "image/jpeg")
        self.assertEqual(c.calls[0]["document"][:3], b"\xff\xd8\xff")
        self.assertEqual(c.calls[0]["copies"], 2)

    def test_single_page_pdf_is_one_job(self) -> None:
        c = FakeClient()
        self.assertEqual(len(go(c, self._pdf(1), copies=3)), 1)
        self.assertEqual(c.calls[0]["copies"], 3)

    def test_multi_page_pdf_sends_one_job_per_page_collated(self) -> None:
        c = FakeClient()
        jobs = go(c, self._pdf(2), copies=2, job_name="Report")
        self.assertEqual(len(jobs), 4)
        docs = [call["document"] for call in c.calls]
        self.assertEqual(docs[0], docs[2])  # page 1 again after the full set
        self.assertEqual(docs[1], docs[3])
        self.assertNotEqual(docs[0], docs[1])
        self.assertEqual([call["copies"] for call in c.calls], [1, 1, 1, 1])
        self.assertEqual(
            [call["job_name"] for call in c.calls],
            ["Report (1/2)", "Report (2/2)", "Report (1/2)", "Report (2/2)"],
        )

    def test_failure_midway_stops_sending(self) -> None:
        c = FakeClient(fail_on=2)
        with self.assertRaises(client_mod.PrintHubResponseError):
            go(c, self._pdf(3))
        self.assertEqual(len(c.calls), 2)


if __name__ == "__main__":
    unittest.main()
