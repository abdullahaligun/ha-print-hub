"""Connection health: open and closed ports, and the sensors built on the reading."""

from __future__ import annotations

import asyncio
import importlib
import socket
import sys
import types
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
health = importlib.import_module("print_hub.health")
defs = importlib.import_module("print_hub.sensor_defs")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Listener:
    """A local TCP server that accepts and drops connections."""

    async def __aenter__(self):
        self.server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        await self.server.wait_closed()


class ConnectTests(unittest.IsolatedAsyncioTestCase):
    async def test_open_port_gives_a_time(self) -> None:
        async with _Listener() as srv:
            ms = await health.connect_time_ms("127.0.0.1", srv.port)
        self.assertIsNotNone(ms)
        self.assertGreaterEqual(ms, 0)

    async def test_closed_port_gives_none(self) -> None:
        self.assertIsNone(await health.connect_time_ms("127.0.0.1", _free_port(), timeout=1))

    async def test_unroutable_address_times_out_instead_of_hanging(self) -> None:
        # 192.0.2.0/24 is reserved for documentation and is never answered
        started = asyncio.get_running_loop().time()
        self.assertIsNone(await health.connect_time_ms("192.0.2.1", 631, timeout=0.3))
        self.assertLess(asyncio.get_running_loop().time() - started, 2)

    async def test_check_reports_print_port_and_web_page_separately(self) -> None:
        async with _Listener() as ipp, _Listener() as web:
            reading = await health.check("127.0.0.1", ipp.port, 42.0, web_ports=(web.port, _free_port()), timeout=1)
        self.assertTrue(reading.ipp_port_open)
        self.assertTrue(reading.web_port_open)
        self.assertEqual(reading.ipp_response_ms, 42.0)

    async def test_stuck_print_service_is_visible(self) -> None:
        """Web page answers, print port does not: the case that looked fine on ping."""
        async with _Listener() as web:
            reading = await health.check("127.0.0.1", _free_port(), None, web_ports=(web.port,), timeout=1)
        self.assertFalse(reading.ipp_port_open)
        self.assertTrue(reading.web_port_open)
        self.assertIsNone(reading.ipp_connect_ms)

    async def test_nothing_answers(self) -> None:
        reading = await health.check("127.0.0.1", _free_port(), None, web_ports=(_free_port(),), timeout=1)
        self.assertFalse(reading.ipp_port_open)
        self.assertFalse(reading.web_port_open)


class HealthSensorTests(unittest.TestCase):
    OK = health.Health(ipp_connect_ms=12.5, web_connect_ms=9.0, ipp_response_ms=80.0)
    DOWN = health.Health(ipp_connect_ms=None, web_connect_ms=None, ipp_response_ms=None)

    def test_keys_are_unique_across_all_entities(self) -> None:
        keys = [d.key for d in (*defs.SENSORS, *defs.BINARY_SENSORS, *defs.HEALTH_SENSORS, *defs.HEALTH_BINARY_SENSORS)]
        self.assertEqual(len(keys), len(set(keys)))

    def test_values(self) -> None:
        s = {d.key: d for d in defs.HEALTH_SENSORS}
        b = {d.key: d for d in defs.HEALTH_BINARY_SENSORS}
        self.assertEqual(s["ipp_connect_time"].value(self.OK), 12.5)
        self.assertEqual(s["ipp_response_time"].value(self.OK), 80.0)
        self.assertTrue(b["ipp_port"].value(self.OK))
        self.assertTrue(b["web_port"].value(self.OK))

    def test_unreachable_printer_gives_off_and_unknown_not_errors(self) -> None:
        s = {d.key: d for d in defs.HEALTH_SENSORS}
        b = {d.key: d for d in defs.HEALTH_BINARY_SENSORS}
        self.assertIsNone(s["ipp_connect_time"].value(self.DOWN))
        self.assertFalse(b["ipp_port"].value(self.DOWN))
        self.assertFalse(b["web_port"].value(self.DOWN))


if __name__ == "__main__":
    unittest.main()
