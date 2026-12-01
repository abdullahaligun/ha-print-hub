"""Upload scans over SFTP. Blocking: call from an executor.

paramiko is imported only when an upload runs, so Home Assistant starts without it
being loaded and the tests can fake it.

The server's identity is checked: the caller passes the SHA256 fingerprint it saved
earlier, and a different key is refused. A first connection with no saved
fingerprint is refused too, unless `trust_on_first_use` is set; then the connection
goes ahead and the new fingerprint is returned so the caller can save it.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
from dataclasses import dataclass

from .ftp_upload import UploadError, _safe_name, _split_ext, check_directory

KEY_TYPES = ("RSAKey", "Ed25519Key", "ECDSAKey")


@dataclass(frozen=True)
class SftpSettings:
    """How to reach the SFTP server."""

    host: str
    port: int = 22
    username: str = ""
    password: str | None = None
    private_key: str | None = None  # PEM text
    key_passphrase: str | None = None
    directory: str = ""
    host_key_fingerprint: str | None = None  # "SHA256:..." saved from an earlier connection
    trust_on_first_use: bool = False
    timeout: float = 30

    def __repr__(self) -> str:  # never print secrets
        return f"SftpSettings(host={self.host!r}, port={self.port}, username={self.username!r}, directory={self.directory!r})"


@dataclass(frozen=True)
class SftpResult:
    """What an upload did."""

    names: list[str]
    host_key_fingerprint: str  # save this and pass it back next time


def fingerprint(key_bytes: bytes) -> str:
    """OpenSSH style fingerprint of a public key: SHA256:<base64 without padding>."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(key_bytes).digest()).decode().rstrip("=")


def _load_key(paramiko, pem: str, passphrase: str | None):  # noqa: ANN001
    for type_name in KEY_TYPES:
        cls = getattr(paramiko, type_name, None)
        if cls is None:
            continue
        try:
            return cls.from_private_key(io.StringIO(pem), password=passphrase or None)
        except Exception:  # noqa: BLE001 - wrong type, wrong passphrase: try the next type
            continue
    raise UploadError("the private key could not be read (wrong format or wrong passphrase)")


def _free_name(sftp, name: str) -> str:  # noqa: ANN001
    stem, ext = _split_ext(name)
    for attempt in range(100):
        candidate = name if attempt == 0 else f"{stem}-{attempt}{ext}"
        try:
            sftp.stat(candidate)
        except FileNotFoundError:
            return candidate
        except OSError as err:  # paramiko raises IOError/OSError with errno 2 for "no such file"
            if getattr(err, "errno", None) == 2:
                return candidate
            raise
    raise UploadError("too many files with the same name on the server")


def upload(settings: SftpSettings, files: list[tuple[str, bytes]]) -> SftpResult:
    """Upload (file name, data) pairs. Existing files are not overwritten."""
    if not files:
        raise UploadError("there is nothing to upload")
    if not settings.host.strip():
        raise UploadError("no server given")
    if not settings.username:
        raise UploadError("no user name given")
    if not settings.password and not settings.private_key:
        raise UploadError("give a password or a private key")
    directory = check_directory(settings.directory)
    names = [(_safe_name(n), d) for n, d in files]

    try:
        import paramiko
    except ImportError as err:  # pragma: no cover - the manifest installs it
        raise UploadError("the paramiko library is not installed") from err

    transport = None
    sftp = None
    try:
        transport = paramiko.Transport((settings.host, settings.port))
        transport.start_client(timeout=settings.timeout)

        seen = fingerprint(transport.get_remote_server_key().asbytes())
        if settings.host_key_fingerprint:
            if not hmac.compare_digest(seen, settings.host_key_fingerprint.strip()):
                raise UploadError("the server's identity changed (host key mismatch); the upload was stopped")
        elif not settings.trust_on_first_use:
            raise UploadError("the server's identity is not known yet; connect once with trust on first use to save it")

        if settings.private_key:
            transport.auth_publickey(settings.username, _load_key(paramiko, settings.private_key, settings.key_passphrase))
        else:
            transport.auth_password(settings.username, settings.password or "")

        sftp = paramiko.SFTPClient.from_transport(transport)
        if directory:
            sftp.chdir(directory)
        used: list[str] = []
        for name, data in names:
            final = _free_name(sftp, name)
            with sftp.open(final, "wx") as handle:  # "x": fail instead of overwriting
                handle.write(data)
            used.append(final)
        return SftpResult(used, seen)
    except UploadError:
        raise
    except paramiko.AuthenticationException as err:
        raise UploadError("the SFTP server refused the user name, password or key") from err
    except FileNotFoundError as err:
        raise UploadError("the remote folder does not exist") from err
    except PermissionError as err:
        raise UploadError("no permission to write in the remote folder") from err
    except (paramiko.SSHException, OSError, EOFError) as err:
        raise UploadError(f"could not upload: {type(err).__name__}: {str(err)[:120]}") from err
    finally:
        for closable in (sftp, transport):
            if closable is not None:
                try:
                    closable.close()
                except Exception:  # noqa: BLE001 - closing must never hide the real result
                    pass
