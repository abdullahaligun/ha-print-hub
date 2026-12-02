"""Scan end to end: check the options against the scanner, scan, hand the pages to every destination.

No Home Assistant imports. Blocking destination work goes through `run_blocking`
(in Home Assistant that is `hass.async_add_executor_job`). A destination that fails
does not stop the others, so a scan is not thrown away because one server is down.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .destinations import DestinationError, clean_name, save_to_folder
from .escl import build_scan_settings
from .ftp_upload import FtpSettings, UploadError
from .ftp_upload import upload as ftp_upload
from .mailer import MailError, SmtpSettings, build_message, send_message
from .scanner import EsclClient
from .secret_refs import SecretError
from .sftp_upload import SftpSettings
from .sftp_upload import upload as sftp_upload

RunBlocking = Callable[..., Awaitable[Any]]
EXTENSIONS = {"pdf": "pdf", "jpeg": "jpg"}
MIME = {"pdf": "application/pdf", "jpg": "image/jpeg"}
USER_ERRORS = (DestinationError, MailError, UploadError, SecretError)


class ScanDeliveryError(Exception):
    """No destination received the scan."""

    def __init__(self, message: str, report: "ScanReport") -> None:
        super().__init__(message)
        self.report = report


@dataclass(frozen=True)
class Delivery:
    """One destination. `run(pages, extension, now)` is blocking and returns a short description."""

    kind: str
    run: Callable[[list[bytes], str, datetime], str]


@dataclass(frozen=True)
class DeliveryResult:
    kind: str
    ok: bool
    detail: str


@dataclass
class ScanReport:
    pages: int
    results: list[DeliveryResult] = field(default_factory=list)

    @property
    def delivered(self) -> bool:
        return any(r.ok for r in self.results)


def _numbered(pages: list[bytes], stem: str, extension: str) -> list[tuple[str, bytes]]:
    if len(pages) == 1:
        return [(f"{stem}.{extension}", pages[0])]
    return [(f"{stem}-{i}.{extension}", page) for i, page in enumerate(pages, start=1)]


def folder_delivery(folder: str, is_allowed: Callable[[str], bool], name: str | None = None) -> Delivery:
    def run(pages: list[bytes], extension: str, now: datetime) -> str:
        paths = save_to_folder(pages, folder, is_allowed, extension=extension, now=now, name=name)
        return f"saved {len(paths)} file(s)"

    return Delivery("folder", run)


def email_delivery(settings: SmtpSettings, recipients: list[str], subject: str = "Scan", body: str = "") -> Delivery:
    def run(pages: list[bytes], extension: str, now: datetime) -> str:
        stem = clean_name(None, now)
        attachments = [(n, d, MIME.get(extension, "application/octet-stream")) for n, d in _numbered(pages, stem, extension)]
        message = build_message(settings.sender, recipients, subject, body, attachments)
        send_message(settings, message)
        return f"sent to {len(recipients)} recipient(s)"

    return Delivery("email", run)


def ftp_delivery(settings: FtpSettings, name: str | None = None) -> Delivery:
    def run(pages: list[bytes], extension: str, now: datetime) -> str:
        files = _numbered(pages, clean_name(name, now), extension)
        used = ftp_upload(settings, files)
        return f"uploaded {len(used)} file(s)"

    return Delivery("ftp", run)


def sftp_delivery(
    settings: SftpSettings, name: str | None = None, on_fingerprint: Callable[[str], None] | None = None
) -> Delivery:
    def run(pages: list[bytes], extension: str, now: datetime) -> str:
        files = _numbered(pages, clean_name(name, now), extension)
        result = sftp_upload(settings, files)
        if on_fingerprint is not None:
            on_fingerprint(result.host_key_fingerprint)  # lets the caller save it for next time
        return f"uploaded {len(result.names)} file(s)"

    return Delivery("sftp", run)


async def run_scan(
    scanner: EsclClient,
    deliveries: list[Delivery],
    run_blocking: RunBlocking,
    *,
    now: datetime,
    source: str = "Platen",
    color: str = "color",
    resolution: int = 300,
    document_format: str = "pdf",
    paper: str = "a4",
    max_pages: int = 1,
) -> ScanReport:
    """Scan, then deliver. Wrong options (EsclError) are caught before the scanner moves."""
    if not deliveries:
        raise ValueError("choose at least one destination for the scan")
    if not 1 <= max_pages <= 50:
        raise ValueError("max_pages must be between 1 and 50")

    caps = await scanner.get_capabilities()
    settings = build_scan_settings(
        caps, source=source, color=color, resolution=resolution, document_format=document_format, paper=paper
    )
    extension = EXTENSIONS[document_format]
    pages = await scanner.scan(settings, max_pages=max_pages)

    report = ScanReport(pages=len(pages))
    for delivery in deliveries:
        try:
            detail = await run_blocking(delivery.run, pages, extension, now)
            report.results.append(DeliveryResult(delivery.kind, True, detail))
        except USER_ERRORS as err:
            report.results.append(DeliveryResult(delivery.kind, False, str(err)))
        except Exception as err:  # noqa: BLE001 - one broken destination must not hide the others
            report.results.append(DeliveryResult(delivery.kind, False, f"unexpected error: {type(err).__name__}"))

    if not report.delivered:
        summary = "; ".join(f"{r.kind}: {r.detail}" for r in report.results)
        raise ScanDeliveryError(f"the scan could not be delivered anywhere ({summary})", report)
    return report
