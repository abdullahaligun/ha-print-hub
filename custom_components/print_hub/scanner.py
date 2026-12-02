"""Asynchronous eSCL (AirScan) client: read capabilities, run a scan, collect the pages.

Like the IPP client it takes the HTTP session as a parameter, so it can be tested
with a fake one. The scanner is only trusted for page data: the job location it
returns is reduced to its path and checked, so a scanner cannot send us elsewhere.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

from .client import PrintHubAuthError, PrintHubConnectionError, PrintHubResponseError
from .escl import Capabilities, parse_capabilities, parse_status

try:  # present inside Home Assistant
    from aiohttp import ClientError as _ClientError
except ImportError:  # pragma: no cover - only when running tests without aiohttp
    _ClientError = OSError

ESCL_ROOT = "/eSCL"
JOBS_PATH = f"{ESCL_ROOT}/ScanJobs"
MAX_DOCUMENT_BYTES = 60 * 1024 * 1024  # one scanned page; a 1200 dpi A4 JPEG stays far below this
BUSY_RETRIES = 10
BUSY_DELAY = 1.5


class PrintHubScanError(PrintHubResponseError):
    """The scanner refused or failed a scan."""


class EsclClient:
    """Talks eSCL to one scanner."""

    def __init__(
        self,
        session: Any,
        host: str,
        port: int = 443,
        *,
        tls: bool = True,
        verify_ssl: bool = False,
        username: str | None = None,
        password: str | None = None,
        timeout: float = 15,
        scan_timeout: float = 120,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._session = session
        self._base = f"{'https' if tls else 'http'}://{host}:{port}"
        self._tls = tls
        self._verify_ssl = verify_ssl
        self._username = username
        self._password = password
        self._timeout = timeout
        self._scan_timeout = scan_timeout
        self._sleep = sleep

    async def _request(
        self, method: str, path: str, *, body: bytes | None = None, timeout: float | None = None
    ) -> tuple[int, dict[str, str], bytes]:
        kwargs: dict[str, Any] = {}
        if body is not None:
            kwargs["data"] = body
            kwargs["headers"] = {"Content-Type": "text/xml"}
        if self._tls:
            kwargs["ssl"] = None if self._verify_ssl else False
        if self._username:
            from aiohttp import BasicAuth  # imported late: only needed with credentials

            kwargs["auth"] = BasicAuth(self._username, self._password or "")
        try:
            async with asyncio.timeout(timeout or self._timeout):
                async with self._session.request(method, self._base + path, **kwargs) as resp:
                    headers = {str(k).lower(): str(v) for k, v in dict(resp.headers).items()}
                    if resp.status in (401, 403):
                        raise PrintHubAuthError(f"scanner answered HTTP {resp.status}")
                    data = b""
                    if resp.status == 200:
                        length = headers.get("content-length")
                        if length and length.isdigit() and int(length) > MAX_DOCUMENT_BYTES:
                            raise PrintHubScanError("the scanner sent a page that is too large")
                        data = await resp.read()
                        if len(data) > MAX_DOCUMENT_BYTES:
                            raise PrintHubScanError("the scanner sent a page that is too large")
                    return resp.status, headers, data
        except TimeoutError as err:
            raise PrintHubConnectionError("timed out") from err
        except (_ClientError, OSError) as err:
            raise PrintHubConnectionError(str(err) or type(err).__name__) from err

    async def get_capabilities(self) -> Capabilities:
        """Read what the scanner can do."""
        status, _, data = await self._request("GET", f"{ESCL_ROOT}/ScannerCapabilities")
        if status != 200:
            raise PrintHubResponseError(f"the scanner answered HTTP {status} to a capabilities request")
        try:
            return parse_capabilities(data)
        except ValueError as err:
            raise PrintHubResponseError(str(err)) from err

    async def get_status(self) -> str:
        """The scanner's state (Idle, Processing, ...)."""
        status, _, data = await self._request("GET", f"{ESCL_ROOT}/ScannerStatus")
        if status != 200:
            raise PrintHubResponseError(f"the scanner answered HTTP {status} to a status request")
        try:
            return parse_status(data)
        except ValueError as err:
            raise PrintHubResponseError(str(err)) from err

    @staticmethod
    def _job_path(location: str | None) -> str:
        """Keep only the path of the Location header, and only if it is a scan job."""
        path = urlsplit(location or "").path.rstrip("/")
        if not path.startswith(f"{JOBS_PATH}/") or ".." in path or len(path) <= len(JOBS_PATH) + 1:
            raise PrintHubScanError("the scanner did not give a valid scan job location")
        return path

    async def scan(self, settings: bytes, max_pages: int = 1) -> list[bytes]:
        """Run one scan and return the pages, as documents in the requested format.

        A flatbed gives one page. A feeder gives pages until the scanner says there
        are no more (HTTP 404), or `max_pages` is reached.
        """
        status, headers, _ = await self._request("POST", JOBS_PATH, body=settings)
        if status == 503:
            raise PrintHubScanError("the scanner is busy")
        if status not in (200, 201):
            raise PrintHubScanError(f"the scanner refused the scan (HTTP {status})")
        job = self._job_path(headers.get("location"))

        pages: list[bytes] = []
        try:
            while len(pages) < max_pages:
                page = await self._next_page(job)
                if page is None:
                    break
                pages.append(page)
        finally:
            try:  # best effort: free the job on the scanner
                await self._request("DELETE", job)
            except Exception:  # noqa: BLE001 - cleanup must never hide the real result or error
                pass
        if not pages:
            raise PrintHubScanError("the scanner returned no page")
        return pages

    async def _next_page(self, job: str) -> bytes | None:
        for _ in range(BUSY_RETRIES):
            status, _, data = await self._request(
                "GET", f"{job}/NextDocument", timeout=self._scan_timeout
            )
            if status == 200:
                return data
            if status == 404:
                return None
            if status == 503:  # still scanning
                await self._sleep(BUSY_DELAY)
                continue
            raise PrintHubScanError(f"the scanner answered HTTP {status} while delivering the page")
        raise PrintHubScanError("the scanner did not deliver the page in time")
