"""The HTTP server of the virtual printer.

It listens on ONE address chosen by the user (never on all interfaces), and hands every
request to VirtualPrinter, which does the checking and the forwarding. See
docs/virtual-printer.md. No Home Assistant imports.
"""

from __future__ import annotations

import ipaddress
import logging

from aiohttp import web

from .upload import UploadRequestError, parse_length, read_limited
from .virtual_printer import CONTENT_TYPE, ClientNotAllowed, VirtualPrinter

_LOGGER = logging.getLogger(__name__)

MAX_PARALLEL = 3  # each request can hold up to 25 MB in memory; this bounds the total
KEEPALIVE_SECONDS = 15


class VirtualServer:
    """Serves one VirtualPrinter on one address and port."""

    def __init__(self, printer: VirtualPrinter, bind: str, port: int, max_parallel: int = MAX_PARALLEL) -> None:
        address = ipaddress.ip_address(bind)  # raises ValueError for text that is not an address
        if address.is_unspecified:
            raise ValueError("the virtual printer must listen on one specific address, not on all interfaces")
        self._printer = printer
        self._bind = bind
        self._port = port
        self._max_parallel = max_parallel
        self._busy = 0
        self._runner: web.AppRunner | None = None
        self.port = port  # the real port once started (useful when 0 was asked for)

    async def start(self) -> int:
        """Start listening. Returns the port in use. Raises OSError when the address cannot be bound."""
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", self._handle)
        runner = web.AppRunner(app, access_log=None, keepalive_timeout=KEEPALIVE_SECONDS)
        await runner.setup()
        # reuse_address is left at its default: on Linux it is on (a restart does not wait for old
        # connections), on Windows it is off. Forcing it on would let a second program share the port there.
        site = web.TCPSite(runner, self._bind, self._port)
        try:
            await site.start()
        except OSError:
            await runner.cleanup()
            raise
        self._runner = runner
        sockets = site._server.sockets if site._server else []  # noqa: SLF001 - the only way to learn the port chosen for port 0
        if sockets:
            self.port = sockets[0].getsockname()[1]
        _LOGGER.info("Virtual printer listening on %s:%s", self._bind, self.port)
        return self.port

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    @staticmethod
    def _drop(request: web.Request) -> web.Response:
        """A client that must not be served gets no answer: the connection is cut."""
        if request.transport is not None:
            request.transport.abort()
        return web.Response(status=204)  # never sent: the connection is gone

    async def _handle(self, request: web.Request) -> web.Response:
        peer = request.transport.get_extra_info("peername") if request.transport else None
        address = peer[0] if peer else ""
        if not self._printer.client_allowed(address):
            return self._drop(request)

        if request.method != "POST":
            return web.Response(status=405, text="method not allowed", headers={"Allow": "POST"})
        if self._busy >= self._max_parallel:
            return web.Response(status=503, text="busy", headers={"Retry-After": "5"})

        self._busy += 1
        try:
            body = await read_limited(
                request.content.iter_chunked(64 * 1024),
                parse_length(request.headers.get("Content-Length")),
                self._printer.max_request_bytes,
            )
            reply = await self._printer.handle(address, request.path, body)
        except UploadRequestError as err:
            return web.Response(status=err.status, text=str(err))
        except ClientNotAllowed:
            return self._drop(request)
        except Exception as err:  # noqa: BLE001 - one bad request must never take the server down
            # The details can name addresses of the other network, and logs get shared; only the type goes at warning level.
            _LOGGER.warning("Virtual printer request failed (%s)", type(err).__name__)
            _LOGGER.debug("Virtual printer request failure details", exc_info=True)
            return web.Response(status=500, text="internal error")
        finally:
            self._busy -= 1

        return web.Response(status=reply.status, body=reply.body, headers={"Content-Type": reply.content_type or CONTENT_TYPE})
