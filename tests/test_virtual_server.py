"""The virtual printer's HTTP server, tested for real on 127.0.0.1. Skipped without aiohttp."""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import socket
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

HAVE = importlib.util.find_spec("aiohttp") is not None
REAL = "192.0.2.13:631"  # documentation address, not a real device
REAL_URI = f"ipp://{REAL}/ipp/print"

if HAVE:
    import aiohttp

    ipp = importlib.import_module("print_hub.ipp")
    vp = importlib.import_module("print_hub.virtual_printer")
    vsrv = importlib.import_module("print_hub.virtual_server")

    def a(tag, name, value):
        n = name.encode()
        return bytes([tag]) + struct.pack(">H", len(n)) + n + struct.pack(">H", len(value)) + value

    def printer_answer():
        out = bytearray(struct.pack(">BBHI", 2, 0, 0, 5)) + bytes([ipp.TAG_OPERATION]) + bytes([ipp.TAG_PRINTER])
        out += a(ipp.TAG_URI, "printer-uri-supported", f"ipp://{REAL}/ipp/print".encode()) + bytes([ipp.TAG_END])
        return bytes(out)

    def request(op=vp.OP_GET_PRINTER_ATTRIBUTES, document=b""):
        return ipp.encode_request(op, "ipp://anything/ipp/print", request_id=5, document=document)


@unittest.skipUnless(HAVE, "aiohttp is not installed")
class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.sent: list[bytes] = []
        self.delay = 0.0

        async def forward(body: bytes) -> bytes:
            self.sent.append(body)
            if self.delay:
                await asyncio.sleep(self.delay)
            return printer_answer()

        self.forward = forward
        self.servers: list = []

    async def asyncTearDown(self) -> None:
        for server in self.servers:
            await server.stop()

    async def start(self, networks=("127.0.0.0/8",), **kwargs):
        printer = vp.VirtualPrinter(forward=self.forward, real_uri=REAL_URI, virtual_authority="print.example:8631", allowed_networks=list(networks), **kwargs.pop("printer", {}))
        server = vsrv.VirtualServer(printer, "127.0.0.1", 0, **kwargs)
        port = await server.start()
        self.servers.append(server)
        return server, f"http://127.0.0.1:{port}"

    async def post(self, url, data, **kwargs):
        async with aiohttp.ClientSession() as session:
            async with session.post(url, data=data, **kwargs) as resp:
                return resp.status, resp.headers.get("Content-Type"), await resp.read()

    async def test_a_request_is_forwarded_and_the_answer_hides_the_real_address(self) -> None:
        _, base = await self.start()
        status, ctype, body = await self.post(base + "/ipp/print", request())
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "application/ipp")
        self.assertNotIn(b"192.0.2.13", body)
        self.assertIn(b"ipp://print.example:8631/ipp/print", body)
        self.assertEqual(len(self.sent), 1)

    async def test_a_print_job_with_a_document_arrives_intact(self) -> None:
        _, base = await self.start()
        doc = bytes(range(256)) * 400
        status, _, _ = await self.post(base + "/ipp/print", request(vp.OP_PRINT_JOB, doc))
        self.assertEqual(status, 200)
        self.assertTrue(self.sent[0].endswith(doc))

    async def test_a_chunked_upload_works_too(self) -> None:
        _, base = await self.start()

        async def chunks():
            raw = request(vp.OP_PRINT_JOB, b"x" * 5000)
            for i in range(0, len(raw), 1000):
                yield raw[i : i + 1000]

        status, _, _ = await self.post(base + "/ipp/print", chunks())
        self.assertEqual(status, 200)
        self.assertTrue(self.sent[0].endswith(b"x" * 5000))

    async def test_a_client_that_is_not_allowed_gets_no_answer_and_nothing_is_forwarded(self) -> None:
        _, base = await self.start(networks=("10.0.0.0/8",))
        with self.assertRaises((aiohttp.ClientError, ConnectionError)):
            await self.post(base + "/ipp/print", request())
        self.assertEqual(self.sent, [])

    async def test_other_methods_and_paths(self) -> None:
        _, base = await self.start()
        async with aiohttp.ClientSession() as session:
            async with session.get(base + "/ipp/print") as resp:
                self.assertEqual(resp.status, 405)
                self.assertEqual(resp.headers.get("Allow"), "POST")
        status, _, _ = await self.post(base + "/admin", request())
        self.assertEqual(status, 404)
        self.assertEqual(self.sent, [])

    async def test_a_body_over_the_limit_is_refused(self) -> None:
        _, base = await self.start(printer={"max_request_bytes": 2000})
        status, _, _ = await self.post(base + "/ipp/print", request(vp.OP_PRINT_JOB, b"x" * 5000))
        self.assertEqual(status, 413)
        self.assertEqual(self.sent, [])

    async def test_garbage_is_a_400_not_a_crash(self) -> None:
        server, base = await self.start()
        status, _, _ = await self.post(base + "/ipp/print", b"GET / HTTP/1.1")
        self.assertEqual(status, 400)
        status, _, _ = await self.post(base + "/ipp/print", request())  # the server is still fine
        self.assertEqual(status, 200)

    async def test_too_many_parallel_requests_get_503(self) -> None:
        _, base = await self.start(max_parallel=1)
        self.delay = 0.5
        first = asyncio.create_task(self.post(base + "/ipp/print", request()))
        await asyncio.sleep(0.15)
        second = await self.post(base + "/ipp/print", request())
        self.assertEqual(second[0], 503)
        self.assertEqual((await first)[0], 200)

    async def test_only_one_specific_address_is_accepted(self) -> None:
        printer = vp.VirtualPrinter(forward=self.forward, real_uri=REAL_URI, virtual_authority="x:1", allowed_networks=["10.0.0.0/8"])
        for bad in ("0.0.0.0", "::", "not-an-address", ""):
            with self.assertRaises(ValueError, msg=bad):
                vsrv.VirtualServer(printer, bad, 0)

    async def test_it_listens_on_the_chosen_address_only(self) -> None:
        server, _ = await self.start()
        sockets = [s for s in server._runner.sites]  # noqa: SLF001
        self.assertEqual(len(sockets), 1)
        # not reachable on another loopback address
        with socket.socket() as probe:
            probe.settimeout(1)
            self.assertNotEqual(probe.connect_ex(("127.0.0.2", server.port)), 0)

    async def test_a_port_in_use_raises_and_a_stopped_server_frees_it(self) -> None:
        server, _ = await self.start()
        printer = vp.VirtualPrinter(forward=self.forward, real_uri=REAL_URI, virtual_authority="x:1", allowed_networks=["127.0.0.0/8"])
        clash = vsrv.VirtualServer(printer, "127.0.0.1", server.port)
        with self.assertRaises(OSError):
            await clash.start()
        port = server.port
        await server.stop()
        again = vsrv.VirtualServer(printer, "127.0.0.1", port)
        await again.start()
        self.servers.append(again)

    async def test_an_error_in_the_printer_is_a_500_and_the_server_survives(self) -> None:
        async def boom(_body):
            raise RuntimeError("internal detail 192.0.2.13")

        self.forward = boom
        _, base = await self.start()
        status, _, body = await self.post(base + "/ipp/print", request())
        self.assertEqual(status, 500)
        self.assertNotIn(b"192.0.2.13", body)


if __name__ == "__main__":
    unittest.main()
