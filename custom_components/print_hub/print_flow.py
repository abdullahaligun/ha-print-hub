"""Print a file end to end: recognise it, convert it if the printer needs that, send the jobs.

No Home Assistant imports. The blocking conversion is handed to `run_blocking`
(in Home Assistant that is `hass.async_add_executor_job`), so the event loop
is never stalled.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from .client import PrintHubClient, PrintJob
from .convert import DEFAULT_DPI, ConversionError, image_to_jpeg, pdf_to_jpegs
from .printing import JPEG, PDF, PNG, detect_format, plan_document

RunBlocking = Callable[..., Awaitable[Any]]


class PrintFileError(Exception):
    """The file cannot be printed; the message is meant for the user."""


async def print_bytes(
    client: PrintHubClient,
    data: bytes,
    supported_formats: tuple[str, ...],
    run_blocking: RunBlocking,
    *,
    job_name: str = "Print Hub",
    copies: int = 1,
    color_mode: str | None = None,
    sides: str | None = None,
    orientation: str | None = None,
    dpi: int = DEFAULT_DPI,
) -> list[PrintJob]:
    """Print a PDF, JPEG or PNG document and return the jobs the printer accepted.

    A document that becomes several pages (a converted PDF) is sent as one job
    per page. For several copies the whole set is sent again each time, so the
    paper comes out collated: page 1, page 2, page 1, page 2.
    """
    plan = plan_document(detect_format(data), supported_formats)
    if plan.action == "unsupported":
        raise PrintFileError(plan.reason)

    source = detect_format(data)
    options = {"color_mode": color_mode, "sides": sides, "orientation": orientation}

    if plan.action == "direct":
        pages = [data]
    else:
        try:
            if source == PDF:
                pages = await run_blocking(pdf_to_jpegs, data, dpi)
            elif source == PNG:
                pages = [await run_blocking(image_to_jpeg, data, dpi)]
            else:  # pragma: no cover - plan_document only converts PDF and PNG today
                raise PrintFileError(f"cannot convert {source}")
        except ConversionError as err:
            raise PrintFileError(str(err)) from err

    target = plan.target or JPEG
    if len(pages) == 1:
        return [
            await client.print_document(pages[0], target, job_name=job_name, copies=copies, **options)
        ]

    jobs: list[PrintJob] = []
    total = len(pages)
    for _ in range(copies):
        for number, page in enumerate(pages, start=1):
            jobs.append(
                await client.print_document(
                    page, target, job_name=f"{job_name} ({number}/{total})", copies=1, **options
                )
            )
    return jobs
