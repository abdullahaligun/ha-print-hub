"""Connection health: can the printer's ports be reached, and how fast do they answer.

Many printers keep answering ping while their print service is stuck, so a
printer can look fine on the network and still refuse every job. Opening a TCP
connection to the print port shows that difference. This module needs no Home
Assistant imports, so it can be tested against a local server.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

CONNECT_TIMEOUT = 3.0
WEB_PORTS = (80, 443)  # the printer's own web page, plain or with TLS


@dataclass(frozen=True)
class Health:
    """One health reading. A time is None when the port did not answer in time."""

    ipp_connect_ms: float | None  # time to open a connection to the print (IPP) port
    web_connect_ms: float | None  # the faster of the web ports that answered
    ipp_response_ms: float | None  # how long the last successful IPP request took

    @property
    def ipp_port_open(self) -> bool:
        return self.ipp_connect_ms is not None

    @property
    def web_port_open(self) -> bool:
        return self.web_connect_ms is not None


async def connect_time_ms(host: str, port: int, timeout: float = CONNECT_TIMEOUT) -> float | None:
    """Milliseconds to open a TCP connection, or None when it fails or takes too long."""
    started = time.monotonic()
    try:
        async with asyncio.timeout(timeout):
            _reader, writer = await asyncio.open_connection(host, port)
    except (TimeoutError, OSError):
        return None
    elapsed = round((time.monotonic() - started) * 1000, 1)
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return elapsed


async def check(
    host: str,
    ipp_port: int,
    ipp_response_ms: float | None = None,
    web_ports: tuple[int, ...] = WEB_PORTS,
    timeout: float = CONNECT_TIMEOUT,
) -> Health:
    """Probe the print port and the web ports at the same time."""
    results = await asyncio.gather(
        connect_time_ms(host, ipp_port, timeout),
        *(connect_time_ms(host, port, timeout) for port in web_ports),
    )
    web = [r for r in results[1:] if r is not None]
    return Health(results[0], min(web) if web else None, ipp_response_ms)
