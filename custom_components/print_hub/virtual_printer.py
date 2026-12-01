"""The virtual printer's forwarding core: check a client's IPP request, pass it to the
real printer, return the answer. No network server and no Home Assistant imports; the
HTTP server that calls this comes next.

See docs/virtual-printer.md for the design and the threat model.
"""

from __future__ import annotations

import ipaddress
import struct
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from .client import PrintHubError
from .ipp import IppError, encode_error_response
from .ipp_rewrite import answer_to_client, request_to_printer

OP_PRINT_JOB = 0x0002
OP_VALIDATE_JOB = 0x0004
OP_CREATE_JOB = 0x0005
OP_SEND_DOCUMENT = 0x0006
OP_GET_JOB_ATTRIBUTES = 0x0009
OP_GET_JOBS = 0x000A
OP_GET_PRINTER_ATTRIBUTES = 0x000B
# Print-URI (0x0003) and Send-URI (0x0007) are not allowed: they make the printer fetch a
# URL chosen by the client. Cancel-Job and all vendor operations are not allowed either.
ALLOWED_OPERATIONS = frozenset(
    {OP_PRINT_JOB, OP_VALIDATE_JOB, OP_CREATE_JOB, OP_SEND_DOCUMENT, OP_GET_JOB_ATTRIBUTES, OP_GET_JOBS, OP_GET_PRINTER_ATTRIBUTES}
)

STATUS_BAD_REQUEST = 0x0400
STATUS_OPERATION_NOT_SUPPORTED = 0x0501
STATUS_SERVICE_UNAVAILABLE = 0x0502

MAX_REQUEST_BYTES = 25 * 1024 * 1024
CONTENT_TYPE = "application/ipp"


class ClientNotAllowed(Exception):
    """The client's address is not in the allow list. The server should not answer at all."""


@dataclass(frozen=True)
class Reply:
    """What to send back over HTTP."""

    status: int
    body: bytes
    content_type: str = CONTENT_TYPE


@dataclass
class VirtualPrinter:
    """Relays IPP between clients and one real printer.

    forward: sends raw IPP bytes to the real printer and returns its raw answer
             (PrintHubClient.forward_raw).
    """

    forward: Callable[[bytes], Awaitable[bytes]]
    real_uri: str  # for example ipp://192.0.2.13:631/ipp/print
    virtual_authority: str  # host:port clients use to reach this virtual printer
    allowed_networks: list[str] = field(default_factory=list)
    path: str = "/ipp/print"
    max_request_bytes: int = MAX_REQUEST_BYTES

    def __post_init__(self) -> None:
        self._networks = [ipaddress.ip_network(n, strict=False) for n in self.allowed_networks]
        real_authority, slash, real_path = self.real_uri.partition("://")[2].partition("/")
        self._to_printer = request_to_printer(self.real_uri)
        self._to_client = answer_to_client(real_authority, (slash + real_path) or "/", self.virtual_authority, self.path)

    # -- checks ----------------------------------------------------------
    def client_allowed(self, address: str) -> bool:
        """Is this client address in an allowed network? An empty list allows nobody."""
        try:
            ip = ipaddress.ip_address(address.split("%")[0])  # drop an IPv6 zone id
        except ValueError:
            return False
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return any(ip in network for network in self._networks)

    def path_allowed(self, request_path: str) -> bool:
        return request_path.split("?", 1)[0].rstrip("/") == self.path.rstrip("/")

    # -- the work --------------------------------------------------------
    async def handle(self, client_address: str, request_path: str, body: bytes) -> Reply:
        """Answer one HTTP POST. Raises ClientNotAllowed for a client that must get no answer."""
        if not self.client_allowed(client_address):
            raise ClientNotAllowed(client_address)
        if not self.path_allowed(request_path):
            return Reply(404, b"not found", "text/plain")
        if len(body) > self.max_request_bytes:
            return Reply(413, b"request too large", "text/plain")
        if len(body) < 9:
            return Reply(400, b"not an IPP message", "text/plain")

        version = (body[0], body[1])
        (operation,) = struct.unpack(">H", body[2:4])
        (request_id,) = struct.unpack(">I", body[4:8])
        if version[0] != 2 and version[0] != 1:
            return Reply(400, b"unsupported IPP version", "text/plain")

        if operation not in ALLOWED_OPERATIONS:
            return self._ipp_error(STATUS_OPERATION_NOT_SUPPORTED, request_id, version, "this operation is not offered by the virtual printer")

        try:
            to_printer = self._to_printer(body)
        except IppError:
            return self._ipp_error(STATUS_BAD_REQUEST, request_id, version, "the request is not valid IPP")

        try:
            answer = await self.forward(to_printer)
        except PrintHubError:
            # Do not say why: the reason could reveal details of the other network.
            return self._ipp_error(STATUS_SERVICE_UNAVAILABLE, request_id, version, "the printer is not available")

        try:
            return Reply(200, self._to_client(answer))
        except IppError:
            return self._ipp_error(STATUS_SERVICE_UNAVAILABLE, request_id, version, "the printer gave an unusable answer")

    @staticmethod
    def _ipp_error(status: int, request_id: int, version: tuple[int, int], message: str) -> Reply:
        return Reply(200, encode_error_response(status, request_id, message, version))  # IPP errors travel in a 200
