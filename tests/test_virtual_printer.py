"""Unit tests for the virtual printer's forwarding core."""

from __future__ import annotations

import asyncio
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
vp = importlib.import_module("print_hub.virtual_printer")
client_mod = importlib.import_module("print_hub.client")

REAL = "192.0.2.13:631"  # documentation address, not a real device
REAL_URI = f"ipp://{REAL}/ipp/print"
VIRTUAL = "print.example:8631"


def a(tag: int, name: str, value: bytes) -> bytes:
    n = name.encode()
    return bytes([tag]) + struct.pack(">H", len(n)) + n + struct.pack(">H", len(value)) + value


def client_request(op: int = vp.OP_PRINT_JOB, uri: str = f"ipp://{VIRTUAL}/ipp/print", document: bytes = b"") -> bytes:
    extra = [(ipp.TAG_URI, "document-uri", b"http://attacker.example/x")] if op in (0x0003, 0x0007) else []
    return ipp.encode_request(op, uri, request_id=77, document=document, operation_attributes=[(t, n, v.decode()) for t, n, v in extra])


def printer_answer() -> bytes:
    out = bytearray(struct.pack(">BBHI", 2, 0, 0, 77))
    out.append(ipp.TAG_OPERATION)
    out += a(ipp.TAG_CHARSET, "attributes-charset", b"utf-8")
    out.append(ipp.TAG_PRINTER)
    out += a(ipp.TAG_URI, "printer-uri-supported", f"ipps://{REAL}/ipp/print".encode())
    out += a(ipp.TAG_URI, "printer-more-info", f"https://{REAL}/".encode())
    out += a(ipp.TAG_ENUM, "printer-state", struct.pack(">i", 3))
    out.append(ipp.TAG_END)
    return bytes(out)


class Spy:
    def __init__(self, answer: bytes | Exception = b"") -> None:
        self.answer = answer or printer_answer()
        self.sent: list[bytes] = []

    async def __call__(self, body: bytes) -> bytes:
        self.sent.append(body)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def make(spy: Spy, **kwargs):
    kwargs.setdefault("allowed_networks", ["192.168.4.0/24"])
    return vp.VirtualPrinter(forward=spy, real_uri=REAL_URI, virtual_authority=VIRTUAL, **kwargs)


def handle(printer, body, address="192.168.4.50", path="/ipp/print"):
    return asyncio.run(printer.handle(address, path, body))


class AccessTests(unittest.TestCase):
    def test_clients_outside_the_allowed_networks_get_no_answer(self) -> None:
        spy = Spy()
        printer = make(spy)
        for address in ("10.0.0.5", "192.168.5.1", "192.168.6.2", "not-an-ip", "", "::1"):
            with self.assertRaises(vp.ClientNotAllowed, msg=address):
                handle(printer, client_request(), address)
        self.assertEqual(spy.sent, [])

    def test_an_empty_allow_list_allows_nobody(self) -> None:
        with self.assertRaises(vp.ClientNotAllowed):
            handle(make(Spy(), allowed_networks=[]), client_request())

    def test_allowed_addresses_including_ipv6_forms(self) -> None:
        printer = make(Spy(), allowed_networks=["192.168.4.0/24", "fd00::/8"])
        for address in ("192.168.4.1", "192.168.4.254", "::ffff:192.168.4.9", "fd00::1", "fd00::1%eth0"):
            self.assertTrue(printer.client_allowed(address), address)
        for address in ("192.168.3.1", "2001:db8::1"):
            self.assertFalse(printer.client_allowed(address), address)

    def test_only_the_ipp_path_is_served(self) -> None:
        spy = Spy()
        printer = make(spy)
        for path in ("/", "/admin", "/ipp/print/../x", "/ipp/printx", "/ipp"):
            self.assertEqual(handle(printer, client_request(), path=path).status, 404, path)
        self.assertEqual(handle(printer, client_request(), path="/ipp/print/").status, 200)
        self.assertEqual(handle(printer, client_request(), path="/ipp/print?x=1").status, 200)
        self.assertEqual(len(spy.sent), 2)


class RequestTests(unittest.TestCase):
    def test_the_printer_sees_its_own_address(self) -> None:
        spy = Spy()
        handle(make(spy), client_request(document=b"%PDF-doc"))
        sent = ipp.decode_response(spy.sent[0])
        self.assertEqual(ipp.first(sent.group(ipp.TAG_OPERATION), "printer-uri"), REAL_URI)
        self.assertTrue(spy.sent[0].endswith(b"%PDF-doc"))
        self.assertNotIn(b"print.example", spy.sent[0])

    def test_allowed_operations_are_forwarded(self) -> None:
        for op in sorted(vp.ALLOWED_OPERATIONS):
            spy = Spy()
            self.assertEqual(handle(make(spy), client_request(op)).status, 200)
            self.assertEqual(len(spy.sent), 1, hex(op))

    def test_other_operations_are_refused_without_reaching_the_printer(self) -> None:
        for op in (0x0003, 0x0007, 0x0008, 0x000C, 0x0012, 0x4001, 0x0000):  # Print-URI, Send-URI, Cancel-Job, Pause, vendor ...
            spy = Spy()
            reply = handle(make(spy), client_request(op))
            self.assertEqual(spy.sent, [], hex(op))
            decoded = ipp.decode_response(reply.body)
            self.assertEqual(decoded.status, vp.STATUS_OPERATION_NOT_SUPPORTED, hex(op))
            self.assertEqual(decoded.request_id, 77)

    def test_garbage_and_oversized_requests(self) -> None:
        spy = Spy()
        printer = make(spy, max_request_bytes=100)
        self.assertEqual(handle(printer, b"hello").status, 400)
        self.assertEqual(handle(printer, b"").status, 400)
        self.assertEqual(handle(printer, client_request(document=b"x" * 200)).status, 413)
        self.assertEqual(handle(make(spy), b"\x09\x00\x00\x0b\x00\x00\x00\x01\x01").status, 400)  # bad version
        self.assertEqual(spy.sent, [])

    def test_a_malformed_ipp_body_gets_an_ipp_bad_request(self) -> None:
        spy = Spy()
        broken = client_request()[:-1]  # no end-of-attributes tag
        reply = handle(make(spy), broken)
        self.assertEqual(ipp.decode_response(reply.body).status, vp.STATUS_BAD_REQUEST)
        self.assertEqual(spy.sent, [])


class AnswerTests(unittest.TestCase):
    def test_the_client_never_sees_the_real_address(self) -> None:
        reply = handle(make(Spy()), client_request(vp.OP_GET_PRINTER_ATTRIBUTES))
        self.assertEqual(reply.status, 200)
        self.assertEqual(reply.content_type, "application/ipp")
        self.assertNotIn(b"192.0.2.13", reply.body)
        printer = ipp.decode_response(reply.body).group(ipp.TAG_PRINTER)
        self.assertEqual(ipp.first(printer, "printer-uri-supported"), f"ipp://{VIRTUAL}/ipp/print")  # ipps becomes ipp
        self.assertEqual(ipp.first(printer, "printer-more-info"), f"http://{VIRTUAL}/")
        self.assertEqual(ipp.first(printer, "printer-state"), 3)

    def test_a_printer_with_a_different_path_is_shown_under_the_virtual_path(self) -> None:
        printer = vp.VirtualPrinter(
            forward=Spy(), real_uri=f"ipp://{REAL}/printers/Queue_1", virtual_authority=VIRTUAL, allowed_networks=["192.168.4.0/24"]
        )
        out = bytearray(struct.pack(">BBHI", 2, 0, 0, 77)) + bytes([ipp.TAG_OPERATION]) + bytes([ipp.TAG_PRINTER])
        out += a(ipp.TAG_URI, "printer-uri-supported", f"ipp://{REAL}/printers/Queue_1".encode()) + bytes([ipp.TAG_END])
        printer.forward = Spy(bytes(out))
        reply = handle(printer, client_request(vp.OP_GET_PRINTER_ATTRIBUTES))
        self.assertEqual(ipp.first(ipp.decode_response(reply.body).group(ipp.TAG_PRINTER), "printer-uri-supported"), f"ipp://{VIRTUAL}/ipp/print")

    def test_printer_trouble_is_reported_without_details(self) -> None:
        for error in (client_mod.PrintHubConnectionError("192.0.2.13 refused"), client_mod.PrintHubAuthError("login for admin"), client_mod.PrintHubResponseError("HTTP 500")):
            reply = handle(make(Spy(error)), client_request())
            decoded = ipp.decode_response(reply.body)
            self.assertEqual(decoded.status, vp.STATUS_SERVICE_UNAVAILABLE)
            self.assertNotIn(b"192.0.2.13", reply.body)
            self.assertNotIn(b"admin", reply.body)

    def test_an_unusable_answer_from_the_printer(self) -> None:
        reply = handle(make(Spy(b"<html>oops</html>")), client_request())
        self.assertEqual(ipp.decode_response(reply.body).status, vp.STATUS_SERVICE_UNAVAILABLE)


class ClientTests(unittest.TestCase):
    def test_forward_raw_sends_and_returns_the_bytes_as_they_are(self) -> None:
        class Resp:
            status = 200

            async def read(self):
                return b"ANSWER"

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return None

        class Session:
            def __init__(self):
                self.calls = []

            def post(self, url, **kwargs):
                self.calls.append((url, kwargs))
                return Resp()

        session = Session()
        c = client_mod.PrintHubClient(session, "192.0.2.13", 631)
        self.assertEqual(asyncio.run(c.forward_raw(b"REQUEST")), b"ANSWER")
        self.assertEqual(session.calls[0][1]["data"], b"REQUEST")


if __name__ == "__main__":
    unittest.main()
