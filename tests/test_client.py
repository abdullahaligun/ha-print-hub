"""Unit tests for the IPP client with a fake HTTP session."""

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
client = importlib.import_module("print_hub.client")


def _a(tag: int, name: str, value: bytes) -> bytes:
    n = name.encode()
    return bytes([tag]) + struct.pack(">H", len(n)) + n + struct.pack(">H", len(value)) + value


def _printer_response(status: int = 0, with_printer_group: bool = True) -> bytes:
    out = bytearray(struct.pack(">BBHI", 2, 0, status, 1))
    out.append(ipp.TAG_OPERATION)
    out += _a(ipp.TAG_CHARSET, "attributes-charset", b"utf-8")
    out += _a(ipp.TAG_LANGUAGE, "attributes-natural-language", b"en")
    if with_printer_group:
        out.append(ipp.TAG_PRINTER)
        out += _a(ipp.TAG_ENUM, "printer-state", struct.pack(">i", 3))
        out += _a(ipp.TAG_INTEGER, "queued-job-count", struct.pack(">i", 1))
        out += _a(0x41, "marker-names", b"black")
        out += _a(ipp.TAG_INTEGER, "marker-levels", struct.pack(">i", 42))
    out.append(ipp.TAG_END)
    return bytes(out)


class _Resp:
    def __init__(self, status: int, body: bytes) -> None:
        self.status, self._body = status, body

    async def read(self) -> bytes:
        return self._body

    async def __aenter__(self) -> "_Resp":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class FakeSession:
    def __init__(self, status: int = 200, body: bytes = b"", raises: Exception | None = None, delay: float = 0) -> None:
        self.status, self.body, self.raises, self.delay = status, body, raises, delay
        self.calls: list[tuple[str, dict]] = []

    def post(self, url: str, **kwargs: object) -> "_Resp":
        self.calls.append((url, kwargs))
        if self.raises:
            raise self.raises
        if self.delay:
            return _Slow(self.delay)  # type: ignore[return-value]
        return _Resp(self.status, self.body)


class _Slow:
    def __init__(self, delay: float) -> None:
        self.delay = delay

    async def __aenter__(self) -> None:
        await asyncio.sleep(self.delay)

    async def __aexit__(self, *exc: object) -> None:
        return None


def run(coro):
    return asyncio.run(coro)


class ClientTests(unittest.TestCase):
    def test_get_printer_success(self) -> None:
        s = FakeSession(body=_printer_response())
        c = client.PrintHubClient(s, "printer.example", 631)
        info = run(c.get_printer())
        self.assertEqual(info.state, "idle")
        self.assertEqual(info.queued_jobs, 1)
        self.assertEqual(info.markers[0].level, 42)
        url, kwargs = s.calls[0]
        self.assertEqual(url, "http://printer.example:631/ipp/print")
        self.assertEqual(kwargs["headers"], {"Content-Type": "application/ipp"})
        self.assertNotIn("auth", kwargs)
        sent = ipp.decode_response(kwargs["data"])
        self.assertEqual(sent.status, ipp.OP_GET_PRINTER_ATTRIBUTES)
        self.assertEqual(ipp.first(sent.group(ipp.TAG_OPERATION), "printer-uri"), "ipp://printer.example:631/ipp/print")

    def test_tls_uses_https_and_ipps(self) -> None:
        s = FakeSession(body=_printer_response())
        c = client.PrintHubClient(s, "p", 443, tls=True, path="ipp/print")
        run(c.get_printer())
        url, kwargs = s.calls[0]
        self.assertEqual(url, "https://p:443/ipp/print")
        self.assertIs(kwargs["ssl"], False)  # self-signed certificates are common on printers
        self.assertEqual(c.printer_uri, "ipps://p:443/ipp/print")

    def test_request_ids_increase(self) -> None:
        s = FakeSession(body=_printer_response())
        c = client.PrintHubClient(s, "p")
        run(c.get_printer())
        run(c.get_printer())
        ids = [ipp.decode_response(call[1]["data"]).request_id for call in s.calls]
        self.assertEqual(ids, [1, 2])

    def test_auth_error(self) -> None:
        c = client.PrintHubClient(FakeSession(status=401), "p")
        with self.assertRaises(client.PrintHubAuthError):
            run(c.get_printer())

    def test_other_http_error(self) -> None:
        c = client.PrintHubClient(FakeSession(status=500), "p")
        with self.assertRaises(client.PrintHubResponseError):
            run(c.get_printer())

    def test_ipp_error_status(self) -> None:
        c = client.PrintHubClient(FakeSession(body=_printer_response(status=0x0400)), "p")
        with self.assertRaises(client.PrintHubResponseError):
            run(c.get_printer())

    def test_garbage_body(self) -> None:
        c = client.PrintHubClient(FakeSession(body=b"<html>hi</html>"), "p")
        with self.assertRaises(client.PrintHubResponseError):
            run(c.get_printer())

    def test_missing_printer_group(self) -> None:
        c = client.PrintHubClient(FakeSession(body=_printer_response(with_printer_group=False)), "p")
        with self.assertRaises(client.PrintHubResponseError):
            run(c.get_printer())

    def test_connection_error(self) -> None:
        c = client.PrintHubClient(FakeSession(raises=ConnectionRefusedError("no route")), "p")
        with self.assertRaises(client.PrintHubConnectionError):
            run(c.get_printer())

    def test_timeout(self) -> None:
        c = client.PrintHubClient(FakeSession(delay=1), "p", timeout=0.05)
        with self.assertRaises(client.PrintHubConnectionError):
            run(c.get_printer())


def _job_response(status: int = 0, job_id: int = 42, state: int = 3, reasons: tuple[str, ...] = ("none",)) -> bytes:
    out = bytearray(struct.pack(">BBHI", 2, 0, status, 1))
    out.append(ipp.TAG_OPERATION)
    out += _a(ipp.TAG_CHARSET, "attributes-charset", b"utf-8")
    out += _a(ipp.TAG_LANGUAGE, "attributes-natural-language", b"en")
    out += _a(0x41, "status-message", b"successful-ok")
    out.append(ipp.TAG_JOB)
    out += _a(ipp.TAG_INTEGER, "job-id", struct.pack(">i", job_id))
    out += _a(ipp.TAG_ENUM, "job-state", struct.pack(">i", state))
    for i, r in enumerate(reasons):
        out += _a(ipp.TAG_KEYWORD, "job-state-reasons" if i == 0 else "", r.encode())
    out.append(ipp.TAG_END)
    return bytes(out)


class PrintDocumentTests(unittest.TestCase):
    DOC = b"\xff\xd8\xff\xe0JPEGDATA"

    def test_success(self) -> None:
        s = FakeSession(body=_job_response(job_id=7, state=5, reasons=("job-printing",)))
        c = client.PrintHubClient(s, "p")
        job = run(c.print_document(self.DOC, "image/jpeg", job_name="Letter", copies=2))
        self.assertEqual((job.job_id, job.state, job.reasons), (7, "processing", ("job-printing",)))
        self.assertEqual(job.message, "successful-ok")
        sent = s.calls[0][1]["data"]
        self.assertTrue(sent.endswith(self.DOC))
        decoded = ipp.decode_response(sent)
        self.assertEqual(decoded.status, ipp.OP_PRINT_JOB)
        self.assertEqual(ipp.first(decoded.group(ipp.TAG_JOB), "copies"), 2)
        self.assertEqual(ipp.first(decoded.group(ipp.TAG_OPERATION), "job-name"), "Letter")

    def test_none_reason_is_dropped(self) -> None:
        job = run(client.PrintHubClient(FakeSession(body=_job_response()), "p").print_document(self.DOC, "image/jpeg"))
        self.assertEqual(job.reasons, ())
        self.assertEqual(job.state, "pending")

    def test_rejected_format_carries_the_ipp_status(self) -> None:
        c = client.PrintHubClient(FakeSession(body=_job_response(status=0x040A)), "p")
        with self.assertRaises(client.PrintHubResponseError) as ctx:
            run(c.print_document(self.DOC, "image/jpeg"))
        self.assertEqual(ctx.exception.status, 0x040A)

    def test_bad_options_are_rejected_before_sending(self) -> None:
        s = FakeSession(body=_job_response())
        c = client.PrintHubClient(s, "p")
        with self.assertRaises(ValueError):
            run(c.print_document(self.DOC, "image/jpeg", copies=0))
        self.assertEqual(s.calls, [])

    def test_unauthorised(self) -> None:
        c = client.PrintHubClient(FakeSession(status=401), "p")
        with self.assertRaises(client.PrintHubAuthError):
            run(c.print_document(self.DOC, "image/jpeg"))


if __name__ == "__main__":
    unittest.main()
