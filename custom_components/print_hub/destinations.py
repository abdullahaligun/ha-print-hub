"""Where finished scans go. This module: a folder.

Blocking file work: call from an executor. The folder comes from a service call,
so it is resolved first and checked with Home Assistant's allow check, and the
file name is cleaned so a name like "../../x" cannot leave the folder.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from datetime import datetime


class DestinationError(Exception):
    """A scan could not be delivered; the message is meant for the user."""


_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def clean_name(name: str | None, now: datetime) -> str:
    """A safe file name stem. Falls back to a time stamp."""
    stem = _UNSAFE.sub("_", name or "").strip("._-")[:80]
    return stem or f"scan-{now:%Y%m%d-%H%M%S}"


def save_to_folder(
    pages: list[bytes],
    folder: str,
    is_allowed: Callable[[str], bool],
    *,
    extension: str,
    now: datetime,
    name: str | None = None,
) -> list[str]:
    """Write each page as a file in the folder and return the paths.

    Existing files are never overwritten: a number is added to the name instead.
    """
    if not pages:
        raise DestinationError("there is nothing to save")
    if not folder or not folder.strip():
        raise DestinationError("no folder given")
    ext = re.sub(r"[^A-Za-z0-9]", "", extension).lower()[:10]
    if not ext:
        raise DestinationError("no file type given")

    try:
        real = os.path.realpath(folder)
    except (OSError, ValueError) as err:
        raise DestinationError("invalid folder path") from err
    if not is_allowed(real):
        raise DestinationError("this folder is not allowed; add it to allowlist_external_dirs in the Home Assistant configuration")
    if not os.path.isdir(real):
        raise DestinationError("the folder does not exist")

    stem = clean_name(name, now)
    written: list[str] = []
    try:
        for index, page in enumerate(pages, start=1):
            if not page:
                raise DestinationError("the scanner returned an empty page")
            base = stem if len(pages) == 1 else f"{stem}-{index}"
            written.append(_write_new(real, base, ext, page))
    except PermissionError as err:
        raise DestinationError("no permission to write in the folder") from err
    except OSError as err:
        raise DestinationError(f"cannot write the file: {err.strerror or err}") from err
    return written


def _write_new(folder: str, base: str, ext: str, data: bytes) -> str:
    """Create a new file; if the name is taken, add -1, -2, ..."""
    for attempt in range(1000):
        suffix = "" if attempt == 0 else f"-{attempt}"
        path = os.path.join(folder, f"{base}{suffix}.{ext}")
        try:
            with open(path, "xb") as handle:  # "x": fail instead of overwriting
                handle.write(data)
            return path
        except FileExistsError:
            continue
    raise DestinationError("too many files with the same name")
