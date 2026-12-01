"""Change the addresses inside an IPP message without touching anything else.

The virtual printer forwards IPP between a client and the real printer. The real
printer's address must never reach the client, and the printer must see its own
address. This module walks the attributes of a message and passes every URI value
(value tag 0x45) through a function. All other bytes, including collections and the
document that follows the attributes, are copied exactly as they were.
"""

from __future__ import annotations

import struct
from collections.abc import Callable

from .ipp import IppError, TAG_END, TAG_URI

HEADER_LENGTH = 8
MAX_VALUE_LENGTH = 0xFFFF


def map_uri_values(message: bytes, mapper: Callable[[str], str]) -> bytes:
    """Return the message with every URI attribute value replaced by mapper(value)."""
    if len(message) < HEADER_LENGTH + 1:
        raise IppError("IPP message too short")

    out = bytearray(message[:HEADER_LENGTH])
    pos = HEADER_LENGTH
    while pos < len(message):
        tag = message[pos]
        out.append(tag)
        pos += 1
        if tag <= 0x0F:  # a delimiter: operation, job, printer ... attributes group or the end
            if tag == TAG_END:
                out += message[pos:]  # the document, copied untouched
                return bytes(out)
            continue

        if pos + 2 > len(message):
            raise IppError("truncated attribute name length")
        (name_length,) = struct.unpack(">H", message[pos : pos + 2])
        name_end = pos + 2 + name_length
        if name_end + 2 > len(message):
            raise IppError("truncated attribute")
        (value_length,) = struct.unpack(">H", message[name_end : name_end + 2])
        value_start = name_end + 2
        value_end = value_start + value_length
        if value_end > len(message):
            raise IppError("truncated attribute value")

        out += message[pos:name_end]  # the name length and the name
        value = message[value_start:value_end]
        if tag == TAG_URI:
            mapped = mapper(value.decode("utf-8", "replace")).encode("utf-8")
            if len(mapped) > MAX_VALUE_LENGTH:
                raise IppError("rewritten address is too long")
            out += struct.pack(">H", len(mapped)) + mapped
        else:
            out += struct.pack(">H", value_length) + value
        pos = value_end

    raise IppError("the message has no end-of-attributes tag")


def swap_authority(real: str, virtual: str, *, to_virtual: bool) -> Callable[[str], str]:
    """A mapper that swaps the host:port of a URI between the real and the virtual printer.

    to_virtual=True (answers going to clients): real -> virtual.
    to_virtual=False (requests going to the printer): virtual -> real.
    Only the authority part (the text between '//' and the next '/') is changed.
    """
    old, new = (real, virtual) if to_virtual else (virtual, real)

    def mapper(uri: str) -> str:
        scheme, sep, rest = uri.partition("://")
        if not sep:
            return uri
        authority, slash, path = rest.partition("/")
        if authority.lower() == old.lower():
            return f"{scheme}://{new}{slash}{path}"
        return uri

    return mapper
