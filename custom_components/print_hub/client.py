"""Asynchronous IPP client for Print Hub.

The HTTP session is passed in (Home Assistant's shared aiohttp session), so this
module has no hard dependency on aiohttp and can be tested with a fake session.
"""

from __future__ import annotations

import asyncio
from typing import Any

from .ipp import (
    OP_GET_PRINTER_ATTRIBUTES,
    TAG_PRINTER,
    IppError,
    IppResponse,
    decode_response,
    encode_request,
)
from .model import PRINTER_ATTRIBUTES, PrinterInfo, parse_printer

try:  # present inside Home Assistant
    from aiohttp import ClientError as _ClientError
except ImportError:  # pragma: no cover - only when running tests without aiohttp
    _ClientError = OSError

DEFAULT_TIMEOUT = 10
DEFAULT_PATH = "/ipp/print"


class PrintHubError(Exception):
    """Base error."""


class PrintHubConnectionError(PrintHubError):
    """The printer could not be reached or did not answer in time."""


class PrintHubAuthError(PrintHubError):
    """The printer refused the credentials."""


class PrintHubResponseError(PrintHubError):
    """The printer answered, but not with a usable IPP response."""


class PrintHubClient:
    """Talks IPP to one printer."""

    def __init__(
        self,
        session: Any,
        host: str,
        port: int = 631,
        *,
        path: str = DEFAULT_PATH,
        tls: bool = False,
        verify_ssl: bool = False,
        username: str | None = None,
        password: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._session = session
        self._host = host
        self._port = port
        self._path = path if path.startswith("/") else "/" + path
        self._tls = tls
        self._verify_ssl = verify_ssl
        self._username = username
        self._password = password
        self._timeout = timeout
        self._request_id = 0

    @property
    def url(self) -> str:
        """HTTP(S) URL of the IPP endpoint."""
        return f"{'https' if self._tls else 'http'}://{self._host}:{self._port}{self._path}"

    @property
    def printer_uri(self) -> str:
        """IPP printer-uri sent inside requests."""
        return f"{'ipps' if self._tls else 'ipp'}://{self._host}:{self._port}{self._path}"

    def _next_id(self) -> int:
        self._request_id = (self._request_id % 0x7FFFFFFF) + 1
        return self._request_id

    async def _post(self, body: bytes) -> bytes:
        kwargs: dict[str, Any] = {
            "data": body,
            "headers": {"Content-Type": "application/ipp"},
        }
        if self._tls:
            kwargs["ssl"] = None if self._verify_ssl else False
        if self._username:
            from aiohttp import BasicAuth  # imported late: only needed with credentials

            kwargs["auth"] = BasicAuth(self._username, self._password or "")
        try:
            async with asyncio.timeout(self._timeout):
                async with self._session.post(self.url, **kwargs) as resp:
                    if resp.status in (401, 403):
                        raise PrintHubAuthError(f"printer answered HTTP {resp.status}")
                    if resp.status != 200:
                        raise PrintHubResponseError(f"printer answered HTTP {resp.status}")
                    return await resp.read()
        except TimeoutError as err:
            raise PrintHubConnectionError("timed out") from err
        except (_ClientError, OSError) as err:
            raise PrintHubConnectionError(str(err) or type(err).__name__) from err

    async def request(self, operation: int, **kwargs: Any) -> IppResponse:
        """Send one IPP request and return the decoded response."""
        body = encode_request(operation, self.printer_uri, request_id=self._next_id(), **kwargs)
        raw = await self._post(body)
        try:
            resp = decode_response(raw)
        except IppError as err:
            raise PrintHubResponseError(str(err)) from err
        if not resp.ok:
            raise PrintHubResponseError(f"IPP status 0x{resp.status:04x}")
        return resp

    async def get_printer(self) -> PrinterInfo:
        """Read the printer's state, ink levels and alerts."""
        resp = await self.request(OP_GET_PRINTER_ATTRIBUTES, requested_attributes=PRINTER_ATTRIBUTES)
        attrs = resp.group(TAG_PRINTER)
        if not attrs:
            raise PrintHubResponseError("no printer attributes in the answer")
        return parse_printer(attrs)
