"""Unit tests for the IPP codec. Run: python -m unittest discover -s tests

The module is loaded by path so that Home Assistant does not need to be installed.
"""

from __future__ import annotations

import importlib.util
import struct
import unittest
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub" / "ipp.py"
_spec = importlib.util.spec_from_file_location("ipp", _PATH)
ipp = importlib.util.module_from_spec(_spec)
import sys

sys.modules["ipp"] = ipp  # dataclasses needs the module registered
_spec.loader.exec_module(ipp)


def _a(tag: int, name: str, value: bytes) -> bytes:
    n = name.encode()
    return bytes([tag]) + struct.pack(">H", len(n)) + n + struct.pack(">H", len(value)) + value


def _response(status: int = 0) -> bytes:
    out = bytearray(struct.pack(">BBHI", 2, 0, status, 7))
    out.append(ipp.TAG_OPERATION)
    out += _a(ipp.TAG_CHARSET, "attributes-charset", b"utf-8")
    out += _a(ipp.TAG_LANGUAGE, "attributes-natural-language", b"en")
    out.append(ipp.TAG_PRINTER)
    out += _a(ipp.TAG_ENUM, "printer-state", struct.pack(">i", 3))
    out += _a(ipp.TAG_BOOLEAN, "printer-is-accepting-jobs", b"\x01")
    out += _a(0x41, "marker-names", b"black ink")
    out += _a(0x41, "", b"color ink")  # second value of the same attribute
    out += _a(ipp.TAG_INTEGER, "marker-levels", struct.pack(">i", 80))
    out += _a(ipp.TAG_INTEGER, "", struct.pack(">i", 55))
    # a collection that must be skipped, with a member inside
    out += _a(ipp.TAG_BEG_COLLECTION, "media-col-database", b"")
    out += _a(ipp.TAG_MEMBER_NAME, "", b"media-size")
    out += _a(ipp.TAG_INTEGER, "", struct.pack(">i", 999))
    out += _a(ipp.TAG_END_COLLECTION, "", b"")
    out += _a(ipp.TAG_INTEGER, "queued-job-count", struct.pack(">i", 2))
    out += _a(0x13, "printer-alert", b"")  # no-value
    out += _a(ipp.TAG_DATETIME, "printer-current-time", bytes([7, 234, 12, 1, 21, 30, 5, 0, 43, 3, 0]))
    out.append(ipp.TAG_END)
    return bytes(out)


class DecodeTests(unittest.TestCase):
    def test_header_and_status(self) -> None:
        r = ipp.decode_response(_response())
        self.assertEqual(r.version, (2, 0))
        self.assertEqual(r.request_id, 7)
        self.assertTrue(r.ok)

    def test_error_status_is_not_ok(self) -> None:
        self.assertFalse(ipp.decode_response(_response(0x0406)).ok)

    def test_printer_attributes(self) -> None:
        p = ipp.decode_response(_response()).group(ipp.TAG_PRINTER)
        self.assertEqual(ipp.first(p, "printer-state"), 3)
        self.assertIs(ipp.first(p, "printer-is-accepting-jobs"), True)
        self.assertEqual(p["marker-names"], ["black ink", "color ink"])
        self.assertEqual(p["marker-levels"], [80, 55])
        self.assertEqual(ipp.first(p, "queued-job-count"), 2)

    def test_collection_is_skipped(self) -> None:
        p = ipp.decode_response(_response()).group(ipp.TAG_PRINTER)
        self.assertNotIn("media-col-database", p)
        self.assertNotIn("media-size", p)
        self.assertEqual(ipp.first(p, "queued-job-count"), 2)  # parsing continued after it

    def test_no_value_and_datetime(self) -> None:
        p = ipp.decode_response(_response()).group(ipp.TAG_PRINTER)
        self.assertEqual(p["printer-alert"], [None])
        t = ipp.first(p, "printer-current-time")
        self.assertEqual((t.year, t.month, t.day, t.hour), (2026, 12, 1, 21))
        self.assertEqual(t.utcoffset().total_seconds(), 3 * 3600)

    def test_missing_group_gives_empty_dict(self) -> None:
        self.assertEqual(ipp.decode_response(_response()).group(ipp.TAG_JOB), {})

    def test_truncated_message_raises(self) -> None:
        with self.assertRaises(ipp.IppError):
            ipp.decode_response(_response()[:40])
        with self.assertRaises(ipp.IppError):
            ipp.decode_response(b"\x02\x00")


class EncodeTests(unittest.TestCase):
    def test_request_roundtrip(self) -> None:
        data = ipp.encode_request(
            ipp.OP_GET_PRINTER_ATTRIBUTES,
            "ipp://printer.example/ipp/print",
            request_id=5,
            requested_attributes=["printer-state", "marker-levels", "marker-names"],
        )
        r = ipp.decode_response(data)  # the layout is the same for requests
        self.assertEqual(r.status, ipp.OP_GET_PRINTER_ATTRIBUTES)
        self.assertEqual(r.request_id, 5)
        op = r.group(ipp.TAG_OPERATION)
        self.assertEqual(ipp.first(op, "printer-uri"), "ipp://printer.example/ipp/print")
        self.assertEqual(op["requested-attributes"], ["printer-state", "marker-levels", "marker-names"])
        self.assertEqual(data[-1], ipp.TAG_END)

    def test_integer_operation_attribute(self) -> None:
        data = ipp.encode_request(
            ipp.OP_GET_JOBS,
            "ipp://x/ipp/print",
            operation_attributes=[(ipp.TAG_INTEGER, "limit", 50), (ipp.TAG_KEYWORD, "which-jobs", "not-completed")],
        )
        op = ipp.decode_response(data).group(ipp.TAG_OPERATION)
        self.assertEqual(ipp.first(op, "limit"), 50)
        self.assertEqual(ipp.first(op, "which-jobs"), "not-completed")


if __name__ == "__main__":
    unittest.main()
