"""Rules for printing a file sent to Home Assistant over HTTP (used by the dashboard card).

No Home Assistant imports. The request body is the raw file; the options travel in the
query string. Nothing is stored: the file is printed and forgotten.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterable, Mapping
from dataclasses import dataclass

from .files import MAX_BYTES
from .printing import COLOR_MODES, ORIENTATIONS, SIDES

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


class UploadRequestError(Exception):
    """The request is not acceptable. `status` is the HTTP status to answer with."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class PrintRequest:
    """What the user asked for, checked."""

    copies: int = 1
    color_mode: str | None = None
    sides: str | None = None
    orientation: str | None = None
    job_name: str = "Print Hub"
    device_id: str | None = None


def _choice(query: Mapping[str, str], key: str, allowed: tuple[str, ...]) -> str | None:
    value = query.get(key)
    if value in (None, ""):
        return None
    if value not in allowed:
        raise UploadRequestError(400, f"{key} must be one of: {', '.join(allowed)}")
    return value


def parse_print_request(query: Mapping[str, str]) -> PrintRequest:
    """Check the query string of a print request."""
    raw_copies = query.get("copies", "1")
    try:
        copies = int(raw_copies)
    except (TypeError, ValueError):
        raise UploadRequestError(400, "copies must be a whole number") from None
    if not 1 <= copies <= 99:
        raise UploadRequestError(400, "copies must be between 1 and 99")

    name = _CONTROL.sub(" ", query.get("job_name", "")).strip()[:80] or "Print Hub"
    device = (query.get("device_id") or "").strip() or None
    if device is not None and (len(device) > 64 or not re.fullmatch(r"[A-Za-z0-9_-]+", device)):
        raise UploadRequestError(400, "device_id is not valid")

    return PrintRequest(
        copies=copies,
        color_mode=_choice(query, "color_mode", COLOR_MODES),
        sides=_choice(query, "sides", SIDES),
        orientation=_choice(query, "orientation", tuple(ORIENTATIONS)),
        job_name=name,
        device_id=device,
    )


async def read_limited(chunks: AsyncIterable[bytes], declared_length: int | None, limit: int = MAX_BYTES) -> bytes:
    """Collect a request body without ever holding more than `limit` bytes.

    A declared length over the limit is refused before reading anything. A body that
    turns out longer than it declared (or than the limit) is cut off as soon as it
    passes the limit.
    """
    if declared_length is not None and declared_length > limit:
        raise UploadRequestError(413, f"the file is too large (the limit is {limit // (1024 * 1024)} MB)")
    received = bytearray()
    async for chunk in chunks:
        received += chunk
        if len(received) > limit:
            raise UploadRequestError(413, f"the file is too large (the limit is {limit // (1024 * 1024)} MB)")
        if declared_length is not None and len(received) > declared_length:
            raise UploadRequestError(400, "the body is longer than its declared length")
    if not received:
        raise UploadRequestError(400, "the file is empty")
    return bytes(received)


def parse_length(header: str | None) -> int | None:
    """A Content-Length header as a number, or None when it is missing or not valid."""
    if header is None or not header.strip().isdigit():
        return None
    return int(header.strip())
