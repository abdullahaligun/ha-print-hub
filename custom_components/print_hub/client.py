"""Asynchronous IPP client for Print Hub.

The HTTP session is passed in (Home Assistant's shared aiohttp session), so this
module has no hard dependency on aiohttp and can be tested with a fake session.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

from .ipp import (
    JOB_STATES,
    OP_GET_JOBS,
    OP_GET_PRINTER_ATTRIBUTES,
    TAG_INTEGER,
    TAG_JOB,
    TAG_KEYWORD,
    TAG_OPERATION,
    TAG_PRINTER,
    IppError,
    IppResponse,
    decode_response,
    encode_request,
    first,
)
from .model import JOB_ATTRIBUTES, PRINTER_ATTRIBUTES, Job, PrinterInfo, parse_jobs, parse_printer
from .printing import build_print_job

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

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status  # IPP status code when the printer returned one


@dataclass(frozen=True)
class PrintJob:
    """What the printer says about a job it accepted."""

    job_id: int | None
    state: str
    reasons: tuple[str, ...]
    message: str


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
        self.last_response_ms: float | None = None  # duration of the last successful request

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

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

    async def _post(self, body: bytes, timeout: float | None = None) -> bytes:
        kwargs: dict[str, Any] = {
            "data": body,
            "headers": {"Content-Type": "application/ipp"},
        }
        if self._tls:
            kwargs["ssl"] = None if self._verify_ssl else False
        if self._username:
            from aiohttp import BasicAuth  # imported late: only needed with credentials

            kwargs["auth"] = BasicAuth(self._username, self._password or "")
        started = time.monotonic()
        try:
            async with asyncio.timeout(timeout or self._timeout):
                async with self._session.post(self.url, **kwargs) as resp:
                    if resp.status in (401, 403):
                        raise PrintHubAuthError(f"printer answered HTTP {resp.status}")
                    if resp.status != 200:
                        raise PrintHubResponseError(f"printer answered HTTP {resp.status}")
                    data = await resp.read()
            self.last_response_ms = round((time.monotonic() - started) * 1000, 1)
            return data
        except TimeoutError as err:
            raise PrintHubConnectionError("timed out") from err
        except (_ClientError, OSError) as err:
            raise PrintHubConnectionError(str(err) or type(err).__name__) from err

    async def request(self, operation: int, **kwargs: Any) -> IppResponse:
        """Send one IPP request and return the decoded response."""
        return await self._send(encode_request(operation, self.printer_uri, request_id=self._next_id(), **kwargs))

    async def forward_raw(self, body: bytes, timeout: float = 120) -> bytes:
        """Send an IPP message as it is and return the printer's answer as it is.

        Used by the virtual printer, which relays messages without interpreting them.
        A print job can take a while to be accepted, so the timeout is longer.
        """
        return await self._post(body, timeout=timeout)

    async def _send(self, body: bytes) -> IppResponse:
        raw = await self._post(body)
        try:
            resp = decode_response(raw)
        except IppError as err:
            raise PrintHubResponseError(str(err)) from err
        if not resp.ok:
            raise PrintHubResponseError(f"IPP status 0x{resp.status:04x}", status=resp.status)
        return resp

    async def print_document(
        self,
        document: bytes,
        document_format: str,
        *,
        job_name: str = "Print Hub",
        copies: int = 1,
        color_mode: str | None = None,
        sides: str | None = None,
        orientation: str | None = None,
    ) -> PrintJob:
        """Send a document to the printer as a Print-Job and return what it says about it."""
        body = build_print_job(
            self.printer_uri,
            document,
            document_format,
            job_name=job_name,
            copies=copies,
            color_mode=color_mode,
            sides=sides,
            orientation=orientation,
            request_id=self._next_id(),
        )
        resp = await self._send(body)
        job = resp.group(TAG_JOB)
        state = first(job, "job-state")
        reasons = tuple(str(r) for r in job.get("job-state-reasons", []) if r not in (None, "", "none"))
        return PrintJob(
            job_id=first(job, "job-id"),
            state=JOB_STATES.get(state, "unknown") if isinstance(state, int) else "unknown",
            reasons=reasons,
            message=str(first(resp.group(TAG_OPERATION), "status-message", "") or ""),
        )

    async def get_jobs(self, which: str = "not-completed", limit: int = 5) -> tuple[Job, ...]:
        """List jobs: which is "not-completed" or "completed". Newest completed job first."""
        if which not in ("not-completed", "completed"):
            raise ValueError("which must be not-completed or completed")
        resp = await self.request(
            OP_GET_JOBS,
            requested_attributes=JOB_ATTRIBUTES,
            operation_attributes=[
                (TAG_KEYWORD, "which-jobs", which),
                (TAG_INTEGER, "limit", max(1, min(int(limit), 50))),
            ],
        )
        return parse_jobs(resp.groups_of(TAG_JOB))

    async def get_printer(self) -> PrinterInfo:
        """Read the printer's state, ink levels and alerts."""
        resp = await self.request(OP_GET_PRINTER_ATTRIBUTES, requested_attributes=PRINTER_ATTRIBUTES)
        attrs = resp.group(TAG_PRINTER)
        if not attrs:
            raise PrintHubResponseError("no printer attributes in the answer")
        return parse_printer(attrs)
