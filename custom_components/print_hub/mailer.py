"""E-mail a scan over SMTP. Blocking: call from an executor.

Uses only the standard library. Addresses and header text are checked so that user
input cannot inject extra headers, and the password never appears in an error.
"""

from __future__ import annotations

import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

MAX_RECIPIENTS = 10
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024  # most mail servers refuse more
SECURITY = ("starttls", "ssl", "none")

_ADDRESS = re.compile(r"^[^@\s<>,;\"']+@[^@\s<>,;\"']+\.[^@\s<>,;\"']+$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


class MailError(Exception):
    """The mail could not be built or sent; the message is meant for the user."""


@dataclass(frozen=True)
class SmtpSettings:
    """How to reach the mail server."""

    host: str
    port: int = 587
    security: str = "starttls"  # "starttls", "ssl" or "none"
    username: str | None = None
    password: str | None = None
    sender: str = ""
    verify_tls: bool = True
    timeout: float = 30

    def __repr__(self) -> str:  # never print the password
        return f"SmtpSettings(host={self.host!r}, port={self.port}, security={self.security!r}, username={self.username!r}, sender={self.sender!r})"


def _one_line(text: str) -> str:
    return _CONTROL.sub(" ", text).strip()


def valid_address(address: str) -> bool:
    return bool(_ADDRESS.match(address or "")) and len(address) <= 254


def build_message(
    sender: str,
    recipients: list[str],
    subject: str,
    body: str,
    attachments: list[tuple[str, bytes, str]],
) -> EmailMessage:
    """Build the mail. Attachments are (file name, data, mime type like 'application/pdf')."""
    recipients = [r.strip() for r in recipients if r and r.strip()]
    if not recipients:
        raise MailError("no recipient given")
    if len(recipients) > MAX_RECIPIENTS:
        raise MailError(f"too many recipients (the limit is {MAX_RECIPIENTS})")
    for address in [sender, *recipients]:
        if not valid_address(address):
            raise MailError(f"'{_one_line(address)[:60]}' is not a valid e-mail address")
    if sum(len(data) for _, data, _ in attachments) > MAX_ATTACHMENT_BYTES:
        raise MailError("the scan is too large to send by e-mail")

    message = EmailMessage()
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message["Subject"] = _one_line(subject)[:200] or "Scan"
    message.set_content(body or "The scan is attached.")
    for filename, data, mime in attachments:
        main, _, sub = (mime or "application/octet-stream").partition("/")
        message.add_attachment(data, maintype=main or "application", subtype=sub or "octet-stream", filename=_one_line(filename)[:120] or "scan")
    return message


def send_message(settings: SmtpSettings, message: EmailMessage) -> None:
    """Send a built message through the server. Raises MailError."""
    if settings.security not in SECURITY:
        raise MailError(f"security must be one of {', '.join(SECURITY)}")
    if not settings.host.strip():
        raise MailError("no mail server given")

    context = ssl.create_default_context()
    if not settings.verify_tls:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

    try:
        if settings.security == "ssl":
            server = smtplib.SMTP_SSL(settings.host, settings.port, timeout=settings.timeout, context=context)
        else:
            server = smtplib.SMTP(settings.host, settings.port, timeout=settings.timeout)
        with server:
            if settings.security == "starttls":
                server.starttls(context=context)
            if settings.username:
                server.login(settings.username, settings.password or "")
            server.send_message(message)
    except smtplib.SMTPAuthenticationError as err:
        raise MailError("the mail server refused the user name or password") from err
    except smtplib.SMTPRecipientsRefused as err:
        raise MailError("the mail server refused the recipient address") from err
    except smtplib.SMTPSenderRefused as err:
        raise MailError("the mail server refused the sender address") from err
    except (smtplib.SMTPException, OSError, ssl.SSLError) as err:
        # str(err) can name the host but never carries the password
        raise MailError(f"could not send the mail: {type(err).__name__}: {err}") from err
