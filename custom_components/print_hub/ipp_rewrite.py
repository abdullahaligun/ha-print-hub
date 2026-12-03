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
    return map_named_uri_values(message, lambda _name, value: mapper(value))


def map_named_uri_values(message: bytes, mapper: Callable[[str, str], str]) -> bytes:
    """Like map_uri_values, but mapper also gets the attribute's name.

    A value of a multi-valued attribute has no name of its own in the message; it
    gets the name of the attribute it continues.
    """
    if len(message) < HEADER_LENGTH + 1:
        raise IppError("IPP message too short")

    out = bytearray(message[:HEADER_LENGTH])
    pos = HEADER_LENGTH
    current_name = ""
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
        if name_length:
            current_name = message[pos + 2 : name_end].decode("utf-8", "replace")
        value = message[value_start:value_end]
        if tag == TAG_URI:
            mapped = mapper(current_name, value.decode("utf-8", "replace")).encode("utf-8")
            if len(mapped) > MAX_VALUE_LENGTH:
                raise IppError("rewritten address is too long")
            out += struct.pack(">H", len(mapped)) + mapped
        else:
            out += struct.pack(">H", value_length) + value
        pos = value_end

    raise IppError("the message has no end-of-attributes tag")


def request_to_printer(real_uri: str) -> Callable[[bytes], bytes]:
    """Prepare a client's request for the real printer: its printer-uri becomes the real one.

    Only the printer-uri attribute is touched. Other URIs a client sends stay as they
    are; the operations the virtual printer allows never make the printer fetch them.
    """

    def convert(message: bytes) -> bytes:
        return map_named_uri_values(message, lambda name, value: real_uri if name == "printer-uri" else value)

    return convert


def _host_of(authority: str) -> str:
    """The lower-cased host of a host[:port] text (an IPv6 address is in square brackets)."""
    authority = authority.rsplit("@", 1)[-1].lower()
    if authority.startswith("["):
        return authority[1:].partition("]")[0]
    return authority.partition(":")[0]


def answer_to_client(real_authority: str, real_path: str, virtual_authority: str, virtual_path: str) -> Callable[[bytes], bytes]:
    """Prepare the printer's answer for a client: no trace of the real address.

    Every URI that points at the real printer is pointed at the virtual one, and uses
    the plain `ipp`/`http` scheme because the virtual printer offers no TLS yet.
    """
    real_path = "/" + real_path.strip("/")
    virtual_path = "/" + virtual_path.strip("/")
    real_host = _host_of(real_authority)

    def mapper(uri: str) -> str:
        scheme, sep, rest = uri.partition("://")
        if not sep:
            return uri
        authority, slash, path = rest.partition("/")
        # Compare the host only: a printer often writes its own address without the port
        # (ipp://host/ipp/print), and any URI that names the real host would show the real address.
        if _host_of(authority) != real_host:
            return uri
        full_path = (slash + path) if slash else ""
        if full_path.rstrip("/") == real_path:
            full_path = virtual_path
        plain = {"ipps": "ipp", "https": "http"}.get(scheme.lower(), scheme)
        return f"{plain}://{virtual_authority}{full_path}"

    def convert(message: bytes) -> bytes:
        return map_uri_values(message, mapper)

    return convert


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
