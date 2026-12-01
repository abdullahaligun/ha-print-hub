"""Unit tests for the connection check used by the config flow."""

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
validation = importlib.import_module("print_hub.validation")


def _a(tag: int, name: str, value: bytes) -> bytes:
    n = name.encode()
    return bytes([tag]) + struct.pack(">H", len(n)) + n + struct.pack(">H", len(value)) + value


def _ok_body() -> bytes:
    out = bytearray(struct.pack(">BBHI", 2, 0, 0, 1))
    out.append(ipp.TAG_OPERATION)
    out += _a(ipp.TAG_CHARSET, "attributes-charset", b"utf-8")
    out.append(ipp.TAG_PRINTER)
    out += _a(ipp.TAG_ENUM, "printer-state", struct.pack(">i", 3))
    out += _a(0x41, "printer-make-and-model", b"Example 100")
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


class _Session:
    def __init__(self, status: int = 200, body: bytes = b"", raises: Exception | None = None) -> None:
        self.status, self.body, self.raises = status, body, raises

    def post(self, url: str, **kwargs: object) -> _Resp:
        if self.raises:
            raise self.raises
        return _Resp(self.status, self.body)


def run(coro):
    return asyncio.run(coro)


DATA = {"host": " Printer.Example ", "port": 631}


class ValidateTests(unittest.TestCase):
    def test_success_returns_info(self) -> None:
        info, err = run(validation.async_validate(_Session(body=_ok_body()), DATA))
        self.assertIsNone(err)
        self.assertEqual(info.model, "Example 100")

    def test_auth_error(self) -> None:
        info, err = run(validation.async_validate(_Session(status=401), DATA))
        self.assertIsNone(info)
        self.assertEqual(err, "invalid_auth")

    def test_unreachable(self) -> None:
        info, err = run(validation.async_validate(_Session(raises=ConnectionRefusedError("x")), DATA))
        self.assertEqual(err, "cannot_connect")

    def test_not_an_ipp_printer(self) -> None:
        info, err = run(validation.async_validate(_Session(body=b"<html></html>"), DATA))
        self.assertEqual(err, "cannot_connect")

    def test_empty_host(self) -> None:
        _, err = run(validation.async_validate(_Session(body=_ok_body()), {"host": "  ", "port": 631}))
        self.assertEqual(err, "cannot_connect")

    def test_unexpected_exception_is_unknown(self) -> None:
        _, err = run(validation.async_validate(_Session(raises=RuntimeError("boom")), DATA))
        self.assertEqual(err, "unknown")


class UniqueIdTests(unittest.TestCase):
    def test_normalised(self) -> None:
        self.assertEqual(validation.unique_id(DATA), "printer.example:631")

    def test_default_port(self) -> None:
        self.assertEqual(validation.unique_id({"host": "p"}), "p:631")


class BuildClientTests(unittest.TestCase):
    def test_blank_credentials_become_none(self) -> None:
        c = validation.build_client(object(), {"host": "p", "port": 443, "ssl": True, "username": "", "password": ""})
        self.assertEqual(c.printer_uri, "ipps://p:443/ipp/print")
        self.assertIsNone(c._username)

    def test_credentials_kept(self) -> None:
        c = validation.build_client(object(), {"host": "p", "username": "u", "password": "pw"})
        self.assertEqual((c._username, c._password), ("u", "pw"))


if __name__ == "__main__":
    unittest.main()
