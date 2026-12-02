"""Safe reading of a document from disk for printing.

The path comes from a service call, so it is treated as untrusted: it is
resolved first (so `..` and symlinks cannot walk out of an allowed folder) and
only then checked against the allow check Home Assistant provides
(`hass.config.is_allowed_path`). Blocking: call from an executor.
"""

from __future__ import annotations

import os
from collections.abc import Callable

from .print_flow import PrintFileError

MAX_BYTES = 25 * 1024 * 1024  # 25 MB


def read_document(path: str, is_allowed: Callable[[str], bool], max_bytes: int = MAX_BYTES) -> bytes:
    """Read a file the user asked to print. Raises PrintFileError with a clear message."""
    if not path or not path.strip():
        raise PrintFileError("no file path given")
    try:
        real = os.path.realpath(path)
    except (OSError, ValueError) as err:
        raise PrintFileError("invalid file path") from err

    if not is_allowed(real):
        raise PrintFileError("this folder is not allowed; add it to allowlist_external_dirs in the Home Assistant configuration")
    if not os.path.exists(real):
        raise PrintFileError("file not found")
    if not os.path.isfile(real):
        raise PrintFileError("the path is not a file")

    try:
        size = os.path.getsize(real)
        if size == 0:
            raise PrintFileError("the file is empty")
        if size > max_bytes:
            raise PrintFileError(f"the file is too large ({size // (1024 * 1024)} MB; the limit is {max_bytes // (1024 * 1024)} MB)")
        with open(real, "rb") as handle:
            data = handle.read(max_bytes + 1)  # read one byte more in case the file grew meanwhile
    except PermissionError as err:
        raise PrintFileError("no permission to read the file") from err
    except OSError as err:
        raise PrintFileError(f"cannot read the file: {err.strerror or err}") from err

    if len(data) > max_bytes:
        raise PrintFileError("the file is too large")
    return data
