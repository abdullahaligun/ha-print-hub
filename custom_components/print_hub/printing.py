"""Printing logic: recognise a document, decide how to feed it to the printer, build the job.

Pure functions, no Home Assistant imports. The actual conversion (PDF or PNG to
JPEG) lives elsewhere; this module only decides whether it is needed.
"""

from __future__ import annotations

from dataclasses import dataclass

from .ipp import (
    OP_PRINT_JOB,
    TAG_ENUM,
    TAG_INTEGER,
    TAG_KEYWORD,
    TAG_MIME,
    TAG_NAME,
    encode_request,
)

PDF = "application/pdf"
JPEG = "image/jpeg"
PNG = "image/png"

ORIENTATIONS = {"portrait": 3, "landscape": 4}
COLOR_MODES = ("color", "monochrome")
SIDES = ("one-sided", "two-sided-long-edge", "two-sided-short-edge")


def detect_format(data: bytes) -> str | None:
    """Recognise a document by its first bytes. None when it is not supported."""
    if data[:5] == b"%PDF-":
        return PDF
    if data[:3] == b"\xff\xd8\xff":
        return JPEG
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return PNG
    return None


@dataclass(frozen=True)
class Plan:
    """How a document will reach the printer."""

    action: str  # "direct", "convert" or "unsupported"
    target: str | None = None  # document format to send; None when unsupported
    reason: str = ""


def plan_document(source: str | None, supported: tuple[str, ...]) -> Plan:
    """Decide whether the document can go straight to the printer.

    `supported` is the printer's document-format-supported list. When it is empty
    (the printer did not say) we assume it takes what it is given.
    """
    if source is None:
        return Plan("unsupported", None, "unrecognised document type (use PDF, JPEG or PNG)")
    if not supported or source in supported:
        return Plan("direct", source)
    if JPEG in supported:
        return Plan("convert", JPEG, f"{source} is not accepted by the printer; converting to JPEG")
    return Plan("unsupported", None, f"the printer accepts none of the formats we can produce ({', '.join(supported)})")


def build_print_job(
    printer_uri: str,
    document: bytes,
    document_format: str,
    *,
    job_name: str = "Print Hub",
    copies: int = 1,
    color_mode: str | None = None,
    sides: str | None = None,
    orientation: str | None = None,
    request_id: int = 1,
) -> bytes:
    """Build a Print-Job request carrying the document."""
    if not 1 <= copies <= 99:
        raise ValueError("copies must be between 1 and 99")
    if color_mode is not None and color_mode not in COLOR_MODES:
        raise ValueError(f"color_mode must be one of {COLOR_MODES}")
    if sides is not None and sides not in SIDES:
        raise ValueError(f"sides must be one of {SIDES}")
    if orientation is not None and orientation not in ORIENTATIONS:
        raise ValueError(f"orientation must be one of {tuple(ORIENTATIONS)}")

    job: list[tuple[int, str, str | int]] = [(TAG_INTEGER, "copies", copies)]
    if color_mode:
        job.append((TAG_KEYWORD, "print-color-mode", color_mode))
    if sides:
        job.append((TAG_KEYWORD, "sides", sides))
    if orientation:
        job.append((TAG_ENUM, "orientation-requested", ORIENTATIONS[orientation]))

    return encode_request(
        OP_PRINT_JOB,
        printer_uri,
        request_id=request_id,
        operation_attributes=[
            (TAG_NAME, "job-name", job_name),
            (TAG_MIME, "document-format", document_format),
        ],
        job_attributes=job,
        document=document,
    )
