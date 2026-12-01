"""Unit tests for building and sending the scan e-mail."""

from __future__ import annotations

import importlib
import socket
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
mailer = importlib.import_module("print_hub.mailer")

PDF = ("scan.pdf", b"%PDF-1.7 data", "application/pdf")


def build(**kwargs):
    args = {"sender": "home@example.com", "recipients": ["me@example.com"], "subject": "Scan", "body": "Hi", "attachments": [PDF]}
    args.update(kwargs)
    return mailer.build_message(**args)


class BuildTests(unittest.TestCase):
    def test_basic_message(self) -> None:
        m = build(recipients=["a@example.com", " b@example.org "])
        self.assertEqual(m["From"], "home@example.com")
        self.assertEqual(m["To"], "a@example.com, b@example.org")
        parts = list(m.iter_attachments())
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0].get_filename(), "scan.pdf")
        self.assertEqual(parts[0].get_content_type(), "application/pdf")
        self.assertEqual(parts[0].get_payload(decode=True), b"%PDF-1.7 data")

    def test_subject_cannot_inject_headers(self) -> None:
        m = build(subject="Hello\r\nBcc: evil@example.com")
        self.assertNotIn("\n", m["Subject"])
        self.assertIsNone(m["Bcc"])
        self.assertEqual(m["Subject"], "Hello Bcc: evil@example.com")

    def test_filename_cannot_inject(self) -> None:
        m = build(attachments=[("a\r\nX: y.pdf", b"x", "application/pdf")])
        self.assertNotIn("\n", list(m.iter_attachments())[0].get_filename())

    def test_bad_addresses(self) -> None:
        for bad in ("", "no-at-sign", "a@b", "a b@example.com", "a@example.com\r\nBcc: x@example.com", "<a@example.com>", "a@example.com,b@example.com"):
            with self.assertRaises(mailer.MailError, msg=repr(bad)):
                build(recipients=[bad] if bad else [])
        with self.assertRaises(mailer.MailError):
            build(sender="nope")

    def test_recipient_limits(self) -> None:
        with self.assertRaises(mailer.MailError):
            build(recipients=[f"u{i}@example.com" for i in range(mailer.MAX_RECIPIENTS + 1)])

    def test_too_large(self) -> None:
        big = ("big.pdf", b"x" * (mailer.MAX_ATTACHMENT_BYTES + 1), "application/pdf")
        with self.assertRaises(mailer.MailError):
            build(attachments=[big])

    def test_defaults(self) -> None:
        m = build(subject="  ", body="")
        self.assertEqual(m["Subject"], "Scan")
        self.assertIn("attached", m.get_body().get_content())

    def test_settings_repr_hides_the_password(self) -> None:
        s = mailer.SmtpSettings(host="mail", username="u", password="s3cret")
        self.assertNotIn("s3cret", repr(s))
        self.assertNotIn("s3cret", str(s))


class SendWithMocksTests(unittest.TestCase):
    def _send(self, **kwargs):
        settings = mailer.SmtpSettings(host="mail.example", sender="home@example.com", **kwargs)
        mailer.send_message(settings, build())

    def test_starttls_login_send(self) -> None:
        with mock.patch("smtplib.SMTP") as smtp:
            self._send(security="starttls", username="u", password="p")
        server = smtp.return_value
        server.starttls.assert_called_once()
        server.login.assert_called_once_with("u", "p")
        server.send_message.assert_called_once()

    def test_ssl_mode_uses_smtp_ssl_and_no_starttls(self) -> None:
        with mock.patch("smtplib.SMTP_SSL") as smtp:
            self._send(security="ssl", port=465)
        server = smtp.return_value
        server.starttls.assert_not_called()
        server.login.assert_not_called()  # no user name given
        server.send_message.assert_called_once()

    def test_certificate_is_verified_by_default(self) -> None:
        import ssl

        with mock.patch("smtplib.SMTP") as smtp:
            self._send(security="starttls")
        context = smtp.return_value.starttls.call_args.kwargs["context"]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)

    def test_verification_can_be_switched_off_explicitly(self) -> None:
        import ssl

        with mock.patch("smtplib.SMTP") as smtp:
            self._send(security="starttls", verify_tls=False)
        context = smtp.return_value.starttls.call_args.kwargs["context"]
        self.assertFalse(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_NONE)

    def test_error_mapping_never_leaks_the_password(self) -> None:
        import smtplib

        cases = {
            smtplib.SMTPAuthenticationError(535, b"bad creds p4ssw0rd"): "user name or password",
            smtplib.SMTPRecipientsRefused({"x": (550, b"no")}): "recipient",
            smtplib.SMTPSenderRefused(553, b"no", "x"): "sender",
        }
        for error, expected in cases.items():
            with mock.patch("smtplib.SMTP") as smtp:
                smtp.return_value.send_message.side_effect = error
                smtp.return_value.login.side_effect = error
                with self.assertRaises(mailer.MailError) as ctx:
                    self._send(security="starttls", username="u", password="p4ssw0rd")
            self.assertIn(expected, str(ctx.exception))
            self.assertNotIn("p4ssw0rd", str(ctx.exception))

    def test_connection_failure(self) -> None:
        with mock.patch("smtplib.SMTP", side_effect=ConnectionRefusedError("refused")):
            with self.assertRaises(mailer.MailError) as ctx:
                self._send(security="none")
        self.assertIn("could not send", str(ctx.exception))

    def test_bad_settings(self) -> None:
        with self.assertRaises(mailer.MailError):
            mailer.send_message(mailer.SmtpSettings(host="x", security="carrier-pigeon"), build())
        with self.assertRaises(mailer.MailError):
            mailer.send_message(mailer.SmtpSettings(host="  "), build())


class FakeServer:
    """A tiny plain SMTP server that records one message."""

    def __init__(self) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.received = b""
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        conn, _ = self.sock.accept()
        with conn:
            f = conn.makefile("rwb")
            f.write(b"220 fake ESMTP\r\n"); f.flush()
            in_data = False
            while True:
                line = f.readline()
                if not line:
                    break
                if in_data:
                    if line == b".\r\n":
                        in_data = False
                        f.write(b"250 queued\r\n"); f.flush()
                    else:
                        self.received += line
                    continue
                cmd = line[:4].upper()
                if cmd == b"EHLO" or cmd == b"HELO":
                    f.write(b"250 fake\r\n")
                elif cmd == b"MAIL" or cmd == b"RCPT":
                    f.write(b"250 ok\r\n")
                elif cmd == b"DATA":
                    f.write(b"354 go\r\n")
                    in_data = True
                elif cmd == b"QUIT":
                    f.write(b"221 bye\r\n"); f.flush()
                    break
                else:
                    f.write(b"250 ok\r\n")
                f.flush()
        self.sock.close()


class EndToEndTests(unittest.TestCase):
    def test_plain_smtp_delivery_to_a_local_server(self) -> None:
        server = FakeServer()
        settings = mailer.SmtpSettings(host="127.0.0.1", port=server.port, security="none", sender="home@example.com", timeout=5)
        mailer.send_message(settings, build(subject="Your scan"))
        server.thread.join(5)
        text = server.received.decode("utf-8", "replace")
        self.assertIn("Subject: Your scan", text)
        self.assertIn("To: me@example.com", text)
        self.assertIn('filename="scan.pdf"', text)


if __name__ == "__main__":
    unittest.main()
