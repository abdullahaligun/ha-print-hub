"""Unit tests for rewriting addresses in IPP messages."""

from __future__ import annotations

import importlib
import struct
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
rw = importlib.import_module("print_hub.ipp_rewrite")

REAL = "192.0.2.13:631"  # documentation address, not a real device
VIRTUAL = "print.example:8631"


def a(tag: int, name: str, value: bytes) -> bytes:
    n = name.encode()
    return bytes([tag]) + struct.pack(">H", len(n)) + n + struct.pack(">H", len(value)) + value


def request(uri: str, document: bytes = b"") -> bytes:
    return ipp.encode_request(ipp.OP_PRINT_JOB, uri, document=document, job_attributes=[(ipp.TAG_INTEGER, "copies", 1)])


def answer() -> bytes:
    """A printer answer with URIs, a collection and a multi-valued URI attribute."""
    out = bytearray(struct.pack(">BBHI", 2, 0, 0, 1))
    out.append(ipp.TAG_OPERATION)
    out += a(ipp.TAG_CHARSET, "attributes-charset", b"utf-8")
    out.append(ipp.TAG_PRINTER)
    out += a(ipp.TAG_URI, "printer-uri-supported", f"ipp://{REAL}/ipp/print".encode())
    out += a(ipp.TAG_URI, "", f"ipps://{REAL}/ipp/print".encode())  # second value of the same attribute
    out += a(ipp.TAG_URI, "printer-more-info", f"http://{REAL}/".encode())
    out += a(ipp.TAG_URI, "printer-icons", b"https://other.example/icon.png")
    out += a(ipp.TAG_BEG_COLLECTION, "media-col-database", b"")
    out += a(ipp.TAG_MEMBER_NAME, "", b"media-source-uri")
    out += a(ipp.TAG_URI, "", f"http://{REAL}/inside-collection".encode())
    out += a(ipp.TAG_END_COLLECTION, "", b"")
    out += a(0x41, "printer-info", f"text mentioning {REAL} is not a URI".encode())
    out.append(ipp.TAG_END)
    return bytes(out)


class MapperTests(unittest.TestCase):
    def test_swap_to_virtual(self) -> None:
        m = rw.swap_authority(REAL, VIRTUAL, to_virtual=True)
        self.assertEqual(m(f"ipp://{REAL}/ipp/print"), f"ipp://{VIRTUAL}/ipp/print")
        self.assertEqual(m(f"http://{REAL}"), f"http://{VIRTUAL}")
        self.assertEqual(m(f"IPP://{REAL.upper()}/x"), f"IPP://{VIRTUAL}/x")  # case does not matter for the host

    def test_swap_to_real(self) -> None:
        m = rw.swap_authority(REAL, VIRTUAL, to_virtual=False)
        self.assertEqual(m(f"ipp://{VIRTUAL}/ipp/print"), f"ipp://{REAL}/ipp/print")

    def test_other_hosts_and_non_uris_are_left_alone(self) -> None:
        m = rw.swap_authority(REAL, VIRTUAL, to_virtual=True)
        for text in ("https://other.example/icon.png", "not a uri", "", f"ipp://{REAL}.evil.example/x", f"ipp://user@{REAL}/x"):
            self.assertEqual(m(text), text, text)


class AnswerToClientTests(unittest.TestCase):
    def test_uris_without_a_port_are_hidden_too(self) -> None:
        """Printers often write their own address without the port: ipp://host/ipp/print."""
        convert = rw.answer_to_client(REAL, "/ipp/print", VIRTUAL, "/ipp/print")
        host = REAL.split(":")[0]
        raw = bytearray(struct.pack(">BBHI", 2, 0, 0, 1))
        raw.append(ipp.TAG_PRINTER)
        raw += a(ipp.TAG_URI, "printer-uri-supported", f"ipp://{host}/ipp/print".encode())
        raw += a(ipp.TAG_URI, "", f"ipps://{host}:443/ipp/print".encode())
        raw += a(ipp.TAG_URI, "printer-more-info", f"http://{host}/".encode())
        raw.append(ipp.TAG_END)
        out = convert(bytes(raw))
        self.assertNotIn(host.encode(), out)
        printer = ipp.decode_response(out).group(ipp.TAG_PRINTER)
        self.assertEqual(printer["printer-uri-supported"], [f"ipp://{VIRTUAL}/ipp/print", f"ipp://{VIRTUAL}/ipp/print"])


class RewriteTests(unittest.TestCase):
    def test_identity_mapper_changes_nothing(self) -> None:
        for message in (request(f"ipp://{REAL}/ipp/print", b"DOC"), answer()):
            self.assertEqual(rw.map_uri_values(message, lambda s: s), message)

    def test_request_address_is_rewritten_and_still_decodes(self) -> None:
        raw = request(f"ipp://{VIRTUAL}/ipp/print", b"%PDF-body")
        out = rw.map_uri_values(raw, rw.swap_authority(REAL, VIRTUAL, to_virtual=False))
        decoded = ipp.decode_response(out)
        self.assertEqual(ipp.first(decoded.group(ipp.TAG_OPERATION), "printer-uri"), f"ipp://{REAL}/ipp/print")
        self.assertTrue(out.endswith(b"%PDF-body"))
        self.assertEqual(ipp.first(decoded.group(ipp.TAG_JOB), "copies"), 1)

    def test_answer_never_shows_the_real_address(self) -> None:
        out = rw.map_uri_values(answer(), rw.swap_authority(REAL, VIRTUAL, to_virtual=True))
        decoded = ipp.decode_response(out)
        printer = decoded.group(ipp.TAG_PRINTER)
        self.assertEqual(printer["printer-uri-supported"], [f"ipp://{VIRTUAL}/ipp/print", f"ipps://{VIRTUAL}/ipp/print"])
        self.assertEqual(ipp.first(printer, "printer-more-info"), f"http://{VIRTUAL}/")
        self.assertEqual(ipp.first(printer, "printer-icons"), "https://other.example/icon.png")
        # the address inside a collection is a URI too and is rewritten
        self.assertIn(f"http://{VIRTUAL}/inside-collection".encode(), out)
        # the only place the real address may remain is plain text, which is not a URI
        self.assertEqual(out.count(REAL.encode()), 1)
        self.assertIn(f"text mentioning {REAL} is not a URI".encode(), out)

    def test_lengths_are_recomputed(self) -> None:
        longer = rw.map_uri_values(request("ipp://a/b"), lambda s: s + "/" + "x" * 300)
        self.assertEqual(ipp.first(ipp.decode_response(longer).group(ipp.TAG_OPERATION), "printer-uri"), "ipp://a/b/" + "x" * 300)
        shorter = rw.map_uri_values(request("ipp://aaaaaaaaaaaa/bbbbbbbb"), lambda s: "ipp://a/b")
        self.assertEqual(ipp.first(ipp.decode_response(shorter).group(ipp.TAG_OPERATION), "printer-uri"), "ipp://a/b")

    def test_a_document_full_of_tag_like_bytes_is_not_parsed(self) -> None:
        doc = bytes(range(256)) * 8 + bytes([ipp.TAG_URI, 0, 3]) + b"abc"
        raw = request(f"ipp://{VIRTUAL}/ipp/print", doc)
        out = rw.map_uri_values(raw, rw.swap_authority(REAL, VIRTUAL, to_virtual=False))
        self.assertTrue(out.endswith(doc))

    def test_everything_but_uris_is_byte_identical(self) -> None:
        raw = answer()
        out = rw.map_uri_values(raw, lambda s: s.upper() if s.startswith("http") else s)
        self.assertEqual(len(out), len(raw))  # upper-casing keeps lengths
        self.assertEqual(out[:8], raw[:8])
        self.assertIn(b"printer-info", out)

    def test_bad_messages_raise(self) -> None:
        good = request(f"ipp://{REAL}/x")
        for bad in (b"", b"\x02\x00", good[:-1], good[:20], good[: good.index(bytes([ipp.TAG_URI])) + 4]):
            with self.assertRaises(ipp.IppError, msg=repr(bad[:12])):
                rw.map_uri_values(bad, lambda s: s)

    def test_a_rewritten_address_that_is_too_long_is_refused(self) -> None:
        with self.assertRaises(ipp.IppError):
            rw.map_uri_values(request("ipp://a/b"), lambda s: "x" * 70000)

    def test_message_without_end_tag(self) -> None:
        head = struct.pack(">BBHI", 2, 0, 0, 1) + bytes([ipp.TAG_OPERATION]) + a(ipp.TAG_CHARSET, "attributes-charset", b"utf-8")
        with self.assertRaises(ipp.IppError):
            rw.map_uri_values(head, lambda s: s)


if __name__ == "__main__":
    unittest.main()
