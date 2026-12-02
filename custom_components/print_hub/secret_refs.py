"""Secrets that live in a file instead of in the configuration.

A secret field (password, private key, key passphrase) may hold `file:/path/to/secret`
instead of the value. The file is read only when a scan is sent, never stored by
Home Assistant and never logged. This is the pattern Docker secrets, Kubernetes
secret volumes and systemd credentials use, so any vault tool that can write a file
works, with no code for a particular vault.

Blocking file work: call from an executor. The path is resolved first and then checked
with Home Assistant's allow check, so `..` and symbolic links cannot reach elsewhere.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

FILE_PREFIX = "file:"
SECRET_FIELDS = ("password", "private_key", "key_passphrase")
MAX_SECRET_BYTES = 16 * 1024  # a private key is a few KB


class SecretError(Exception):
    """A secret could not be read. The message names the file, never its content."""


def is_reference(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(FILE_PREFIX)


def read_secret_file(reference: str, is_allowed: Callable[[str], bool]) -> str:
    """Read the secret a `file:` reference points to."""
    path = reference[len(FILE_PREFIX):].strip()
    if not path:
        raise SecretError("the secret reference has no file path")
    try:
        real = os.path.realpath(path)
    except (OSError, ValueError) as err:
        raise SecretError("the secret file path is invalid") from err
    if not is_allowed(real):
        raise SecretError(f"the secret file '{path}' is in a folder that is not allowed; add it to allowlist_external_dirs")
    if not os.path.isfile(real):
        raise SecretError(f"the secret file '{path}' was not found")
    try:
        size = os.path.getsize(real)
        if size == 0:
            raise SecretError(f"the secret file '{path}' is empty")
        if size > MAX_SECRET_BYTES:
            raise SecretError(f"the secret file '{path}' is too large for a secret")
        with open(real, "rb") as handle:
            raw = handle.read(MAX_SECRET_BYTES + 1)
    except PermissionError as err:
        raise SecretError(f"no permission to read the secret file '{path}'") from err
    except OSError as err:
        raise SecretError(f"cannot read the secret file '{path}'") from err
    if len(raw) > MAX_SECRET_BYTES:
        raise SecretError(f"the secret file '{path}' is too large for a secret")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as err:
        raise SecretError(f"the secret file '{path}' is not text") from err
    text = text.rstrip("\r\n")  # editors and `echo` add a final line break
    if not text:
        raise SecretError(f"the secret file '{path}' is empty")
    return text


def resolve(value: Any, is_allowed: Callable[[str], bool]) -> Any:
    """A `file:` reference becomes the secret; any other value is returned unchanged."""
    return read_secret_file(value, is_allowed) if is_reference(value) else value


def has_references(config: dict[str, Any]) -> bool:
    return any(is_reference(config.get(field)) for field in SECRET_FIELDS)


def resolve_config(config: dict[str, Any], is_allowed: Callable[[str], bool]) -> dict[str, Any]:
    """A copy of a destination with every secret reference replaced by the secret."""
    resolved = dict(config)
    for field in SECRET_FIELDS:
        if is_reference(resolved.get(field)):
            try:
                resolved[field] = read_secret_file(resolved[field], is_allowed)
            except SecretError as err:
                raise SecretError(f"{field}: {err}") from err
    return resolved
