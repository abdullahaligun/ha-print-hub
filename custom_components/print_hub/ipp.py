"""Minimal IPP (RFC 8010/8011) request encoder and response decoder.

Pure Python, no dependencies. Only what Print Hub needs: build
Get-Printer-Attributes / Get-Jobs requests and decode the answers.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

# Operations
OP_PRINT_JOB = 0x0002
OP_GET_JOBS = 0x000A
OP_GET_PRINTER_ATTRIBUTES = 0x000B

# Delimiter tags
TAG_OPERATION = 0x01
TAG_JOB = 0x02
TAG_END = 0x03
TAG_PRINTER = 0x04

# Value tags
TAG_INTEGER = 0x21
TAG_BOOLEAN = 0x22
TAG_ENUM = 0x23
TAG_DATETIME = 0x31
TAG_BEG_COLLECTION = 0x34
TAG_END_COLLECTION = 0x37
TAG_MEMBER_NAME = 0x4A
TAG_TEXT_WITH_LANGUAGE = 0x35
TAG_NAME_WITH_LANGUAGE = 0x36
TAG_NAME = 0x42
TAG_KEYWORD = 0x44
TAG_URI = 0x45
TAG_CHARSET = 0x47
TAG_LANGUAGE = 0x48
TAG_MIME = 0x49

PRINTER_STATES = {3: "idle", 4: "processing", 5: "stopped"}
JOB_STATES = {
    3: "pending",
    4: "pending-held",
    5: "processing",
    6: "processing-stopped",
    7: "canceled",
    8: "aborted",
    9: "completed",
}

Value = str | int | bool | bytes | datetime | None


class IppError(Exception):
    """Raised for malformed IPP data."""


@dataclass
class IppResponse:
    """A decoded IPP response."""

    version: tuple[int, int]
    status: int
    request_id: int
    groups: list[tuple[int, dict[str, list[Value]]]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True for successful-ok and its successful-* variants (< 0x0100)."""
        return self.status < 0x0100

    def group(self, tag: int) -> dict[str, list[Value]]:
        """Return the first group with the given delimiter tag, or {}."""
        for t, attrs in self.groups:
            if t == tag:
                return attrs
        return {}

    def groups_of(self, tag: int) -> list[dict[str, list[Value]]]:
        """Return every group with the given delimiter tag."""
        return [attrs for t, attrs in self.groups if t == tag]


def _attr(tag: int, name: str, value: bytes) -> bytes:
    n = name.encode()
    return bytes([tag]) + struct.pack(">H", len(n)) + n + struct.pack(">H", len(value)) + value


def encode_request(
    operation: int,
    printer_uri: str,
    *,
    request_id: int = 1,
    requested_attributes: list[str] | None = None,
    operation_attributes: list[tuple[int, str, Value]] | None = None,
    job_attributes: list[tuple[int, str, Value]] | None = None,
    document: bytes = b"",
    user: str = "print-hub",
) -> bytes:
    """Build an IPP 2.0 request. A document body, if given, follows the attributes."""
    out = bytearray(struct.pack(">BBHI", 2, 0, operation, request_id))
    out.append(TAG_OPERATION)
    out += _attr(TAG_CHARSET, "attributes-charset", b"utf-8")
    out += _attr(TAG_LANGUAGE, "attributes-natural-language", b"en")
    out += _attr(TAG_URI, "printer-uri", printer_uri.encode())
    out += _attr(TAG_NAME, "requesting-user-name", user.encode())
    for tag, name, value in operation_attributes or []:
        out += _attr(tag, name, _encode_value(tag, value))
    for i, name in enumerate(requested_attributes or []):
        out += _attr(TAG_KEYWORD, "requested-attributes" if i == 0 else "", name.encode())
    if job_attributes:
        out.append(TAG_JOB)
        for tag, name, value in job_attributes:
            out += _attr(tag, name, _encode_value(tag, value))
    out.append(TAG_END)
    return bytes(out) + document


def encode_error_response(status: int, request_id: int, message: str, version: tuple[int, int] = (2, 0)) -> bytes:
    """A minimal IPP response that carries only a status code and a message."""
    out = bytearray(struct.pack(">BBHI", version[0], version[1], status, request_id))
    out.append(TAG_OPERATION)
    out += _attr(TAG_CHARSET, "attributes-charset", b"utf-8")
    out += _attr(TAG_LANGUAGE, "attributes-natural-language", b"en")
    out += _attr(0x41, "status-message", message.encode("utf-8")[:255])  # textWithoutLanguage
    out.append(TAG_END)
    return bytes(out)


def _encode_value(tag: int, value: Value) -> bytes:
    if tag in (TAG_INTEGER, TAG_ENUM):
        return struct.pack(">i", int(value))  # type: ignore[arg-type]
    if tag == TAG_BOOLEAN:
        return b"\x01" if value else b"\x00"
    if isinstance(value, bytes):
        return value
    return str(value).encode()


def _decode_datetime(raw: bytes) -> datetime | None:
    if len(raw) != 11:
        return None
    year, month, day, hour, minute, second, deci = struct.unpack(">HBBBBBB", raw[:8])
    sign = -1 if raw[8:9] == b"-" else 1
    tz = timezone(sign * timedelta(hours=raw[9], minutes=raw[10]))
    try:
        return datetime(year, month, day, hour, minute, second, deci * 100000, tz)
    except ValueError:
        return None


def _decode_with_language(raw: bytes) -> str:
    """Text of a textWithLanguage or nameWithLanguage value.

    The value holds a length-prefixed language tag, then a length-prefixed text.
    Reading it as plain text would show the length bytes and "en-us" in front of
    the real text, as an HP printer's job names did. A value that does not have
    this shape is returned as plain text.
    """
    try:
        (lang_len,) = struct.unpack(">H", raw[:2])
        start = 2 + lang_len
        (text_len,) = struct.unpack(">H", raw[start : start + 2])
        text = raw[start + 2 : start + 2 + text_len]
        if len(text) == text_len and start + 2 + text_len == len(raw):
            return text.decode("utf-8", "replace")
    except struct.error:
        pass
    return raw.decode("utf-8", "replace")


def decode_response(data: bytes) -> IppResponse:
    """Decode an IPP response or request body into groups of attributes.

    Collection values are skipped (Print Hub does not need them). A value
    with an empty name continues the previous attribute (a multi-valued one).
    """
    if len(data) < 9:
        raise IppError("IPP message too short")
    major, minor, status, request_id = struct.unpack(">BBHI", data[:8])
    resp = IppResponse((major, minor), status, request_id)

    pos = 8
    group: dict[str, list[Value]] | None = None
    name = ""
    depth = 0
    while pos < len(data):
        tag = data[pos]
        pos += 1
        if tag <= 0x0F:
            if tag == TAG_END:
                break
            group = {}
            resp.groups.append((tag, group))
            continue
        if pos + 2 > len(data):
            raise IppError("truncated attribute name length")
        (nlen,) = struct.unpack(">H", data[pos : pos + 2])
        pos += 2
        n = data[pos : pos + nlen].decode("utf-8", "replace")
        pos += nlen
        if pos + 2 > len(data):
            raise IppError("truncated attribute value length")
        (vlen,) = struct.unpack(">H", data[pos : pos + 2])
        pos += 2
        raw = data[pos : pos + vlen]
        if len(raw) != vlen:
            raise IppError("truncated attribute value")
        pos += vlen

        if tag == TAG_BEG_COLLECTION:
            depth += 1
            continue
        if tag == TAG_END_COLLECTION:
            depth -= 1
            continue
        if depth > 0 or tag == TAG_MEMBER_NAME:
            continue
        if nlen:
            name = n
        if group is None:
            continue

        value: Value
        if tag in (TAG_INTEGER, TAG_ENUM):
            value = struct.unpack(">i", raw)[0] if vlen == 4 else None
        elif tag == TAG_BOOLEAN:
            value = bool(raw[0]) if raw else None
        elif tag == TAG_DATETIME:
            value = _decode_datetime(raw)
        elif tag in (0x10, 0x12, 0x13):  # out-of-band: unsupported, unknown, no-value
            value = None
        elif tag in (0x30, 0x32, 0x33):  # octetString, resolution, rangeOfInteger
            value = bytes(raw)
        elif tag in (TAG_TEXT_WITH_LANGUAGE, TAG_NAME_WITH_LANGUAGE):
            value = _decode_with_language(raw)
        else:
            value = raw.decode("utf-8", "replace")
        group.setdefault(name, []).append(value)
    return resp


def first(attrs: dict[str, list[Value]], name: str, default: Any = None) -> Any:
    """First value of an attribute, or default."""
    values = attrs.get(name)
    return values[0] if values else default
