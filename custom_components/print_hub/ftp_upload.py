"""Upload scans to an FTP or FTPS server. Blocking: call from an executor.

Standard library only. FTPS (explicit TLS) is the normal way. Plain FTP sends the
password unencrypted, so it is refused unless the caller says explicitly that it is
allowed (`allow_insecure=True`).
"""

from __future__ import annotations

import ftplib
import io
import re
import ssl
from dataclasses import dataclass

SECURITY = ("ftps", "none")
_BAD_PATH_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


class UploadError(Exception):
    """An upload failed; the message is meant for the user and never contains the password."""


@dataclass(frozen=True)
class FtpSettings:
    """How to reach the FTP server."""

    host: str
    port: int = 21
    security: str = "ftps"  # "ftps" (explicit TLS) or "none" (plain, insecure)
    username: str = "anonymous"
    password: str = ""
    directory: str = ""
    verify_tls: bool = True
    allow_insecure: bool = False
    timeout: float = 30

    def __repr__(self) -> str:  # never print the password
        return f"FtpSettings(host={self.host!r}, port={self.port}, security={self.security!r}, username={self.username!r}, directory={self.directory!r})"


def check_directory(directory: str) -> str:
    """A remote directory must be plain: no control characters, no '..' step."""
    directory = (directory or "").strip()
    if _BAD_PATH_CHARS.search(directory):
        raise UploadError("the remote folder contains invalid characters")
    if ".." in re.split(r"[\\/]+", directory):
        raise UploadError("the remote folder must not contain '..'")
    return directory


def _safe_name(name: str) -> str:
    cleaned = _UNSAFE_NAME.sub("_", name or "").strip("._-")[:100]
    if not cleaned:
        raise UploadError("invalid file name")
    return cleaned


def _split_ext(name: str) -> tuple[str, str]:
    stem, dot, ext = name.rpartition(".")
    return (stem, "." + ext) if dot and stem else (name, "")


def _free_name(ftp: ftplib.FTP, name: str) -> str:
    """The first name that does not exist yet on the server: name, name-1, name-2, ..."""
    stem, ext = _split_ext(name)
    for attempt in range(100):
        candidate = name if attempt == 0 else f"{stem}-{attempt}{ext}"
        try:
            ftp.size(candidate)
        except ftplib.error_perm:
            return candidate  # 550: it does not exist
        except ftplib.error_reply:
            return candidate
    raise UploadError("too many files with the same name on the server")


def upload(settings: FtpSettings, files: list[tuple[str, bytes]]) -> list[str]:
    """Upload (file name, data) pairs. Existing files are not overwritten. Returns the names used."""
    if not files:
        raise UploadError("there is nothing to upload")
    if settings.security not in SECURITY:
        raise UploadError(f"security must be one of {', '.join(SECURITY)}")
    if not settings.host.strip():
        raise UploadError("no server given")
    if settings.security == "none" and not settings.allow_insecure:
        raise UploadError("plain FTP sends the password unencrypted; use FTPS, or allow insecure FTP explicitly")
    directory = check_directory(settings.directory)
    names = [(_safe_name(n), d) for n, d in files]

    try:
        if settings.security == "ftps":
            context = ssl.create_default_context()
            if not settings.verify_tls:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            ftp: ftplib.FTP = ftplib.FTP_TLS(context=context, timeout=settings.timeout)
        else:
            ftp = ftplib.FTP(timeout=settings.timeout)

        with ftp:
            ftp.connect(settings.host, settings.port)
            ftp.login(settings.username, settings.password)
            if settings.security == "ftps":
                ftp.prot_p()  # encrypt the data connection too
            ftp.voidcmd("TYPE I")
            if directory:
                ftp.cwd(directory)
            used: list[str] = []
            for name, data in names:
                final = _free_name(ftp, name)
                ftp.storbinary(f"STOR {final}", io.BytesIO(data))
                used.append(final)
            return used
    except ftplib.error_perm as err:
        text = str(err)
        if text.startswith("530"):
            raise UploadError("the FTP server refused the user name or password") from err
        if text.startswith("550"):
            raise UploadError("the FTP server refused the folder or file (does the folder exist, and may you write there?)") from err
        raise UploadError(f"the FTP server refused the request: {text[:120]}") from err
    except (ftplib.Error, OSError, ssl.SSLError, EOFError) as err:
        raise UploadError(f"could not upload: {type(err).__name__}: {str(err)[:120]}") from err
