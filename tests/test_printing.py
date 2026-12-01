"""Unit tests for the printing logic and the extended IPP encoder."""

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
ipp = importlib.import_module("print_hub.ipp")
printing = importlib.import_module("print_hub.printing")
model = importlib.import_module("print_hub.model")

PRINTER_FORMATS = ("image/jpeg", "image/urf", "image/pwg-raster", "application/PCLm")
URI = "ipp://printer.example:631/ipp/print"


class DetectTests(unittest.TestCase):
    def test_formats(self) -> None:
        self.assertEqual(printing.detect_format(b"%PDF-1.7 ..."), "application/pdf")
        self.assertEqual(printing.detect_format(b"\xff\xd8\xff\xe0abc"), "image/jpeg")
        self.assertEqual(printing.detect_format(b"\x89PNG\r\n\x1a\nabc"), "image/png")

    def test_unknown_and_empty(self) -> None:
        self.assertIsNone(printing.detect_format(b"hello world"))
        self.assertIsNone(printing.detect_format(b""))


class PlanTests(unittest.TestCase):
    def test_jpeg_goes_direct(self) -> None:
        p = printing.plan_document("image/jpeg", PRINTER_FORMATS)
        self.assertEqual((p.action, p.target), ("direct", "image/jpeg"))

    def test_pdf_is_converted_for_this_printer(self) -> None:
        p = printing.plan_document("application/pdf", PRINTER_FORMATS)
        self.assertEqual((p.action, p.target), ("convert", "image/jpeg"))

    def test_png_is_converted(self) -> None:
        self.assertEqual(printing.plan_document("image/png", PRINTER_FORMATS).action, "convert")

    def test_pdf_goes_direct_when_printer_takes_pdf(self) -> None:
        p = printing.plan_document("application/pdf", ("application/pdf", "image/jpeg"))
        self.assertEqual(p.action, "direct")

    def test_printer_that_does_not_say_gets_the_document_as_is(self) -> None:
        self.assertEqual(printing.plan_document("application/pdf", ()).action, "direct")

    def test_unsupported_when_no_usable_target(self) -> None:
        p = printing.plan_document("application/pdf", ("image/urf",))
        self.assertEqual(p.action, "unsupported")
        self.assertIsNone(p.target)

    def test_unknown_source(self) -> None:
        self.assertEqual(printing.plan_document(None, PRINTER_FORMATS).action, "unsupported")


class BuildJobTests(unittest.TestCase):
    def test_job_roundtrip(self) -> None:
        doc = b"\xff\xd8\xff\xe0JPEGDATA"
        data = printing.build_print_job(
            URI, doc, "image/jpeg", job_name="Test", copies=3, color_mode="monochrome", sides="one-sided",
            orientation="landscape", request_id=9,
        )
        self.assertTrue(data.endswith(doc))
        r = ipp.decode_response(data)
        self.assertEqual(r.status, ipp.OP_PRINT_JOB)
        self.assertEqual(r.request_id, 9)
        op = r.group(ipp.TAG_OPERATION)
        self.assertEqual(ipp.first(op, "job-name"), "Test")
        self.assertEqual(ipp.first(op, "document-format"), "image/jpeg")
        self.assertEqual(ipp.first(op, "printer-uri"), URI)
        job = r.group(ipp.TAG_JOB)
        self.assertEqual(ipp.first(job, "copies"), 3)
        self.assertEqual(ipp.first(job, "print-color-mode"), "monochrome")
        self.assertEqual(ipp.first(job, "sides"), "one-sided")
        self.assertEqual(ipp.first(job, "orientation-requested"), 4)

    def test_defaults_only_send_copies(self) -> None:
        job = ipp.decode_response(printing.build_print_job(URI, b"x", "image/jpeg")).group(ipp.TAG_JOB)
        self.assertEqual(list(job), ["copies"])
        self.assertEqual(ipp.first(job, "copies"), 1)

    def test_document_bytes_are_not_parsed_as_attributes(self) -> None:
        # A document full of tag-looking bytes must not confuse the decoder.
        doc = bytes(range(256)) * 4
        data = printing.build_print_job(URI, doc, "image/jpeg")
        self.assertTrue(data.endswith(doc))
        self.assertEqual(ipp.first(ipp.decode_response(data).group(ipp.TAG_JOB), "copies"), 1)

    def test_validation(self) -> None:
        for kwargs in ({"copies": 0}, {"copies": 100}, {"color_mode": "rainbow"}, {"sides": "x"}, {"orientation": "up"}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                printing.build_print_job(URI, b"x", "image/jpeg", **kwargs)


class ModelFormatsTests(unittest.TestCase):
    def test_supported_formats_are_read(self) -> None:
        info = model.parse_printer({"document-format-supported": list(PRINTER_FORMATS)})
        self.assertEqual(info.document_formats, PRINTER_FORMATS)
        self.assertEqual(model.parse_printer({}).document_formats, ())
        self.assertIn("document-format-supported", model.PRINTER_ATTRIBUTES)


if __name__ == "__main__":
    unittest.main()
