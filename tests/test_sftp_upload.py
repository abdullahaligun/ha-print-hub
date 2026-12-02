"""Unit tests for the SFTP upload, with a fake paramiko module."""

from __future__ import annotations

import base64
import hashlib
import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
sftp_mod = importlib.import_module("print_hub.sftp_upload")
UploadError = importlib.import_module("print_hub.ftp_upload").UploadError

KEY_BYTES = b"fake-public-key-bytes"
FINGERPRINT = "SHA256:" + base64.b64encode(hashlib.sha256(KEY_BYTES).digest()).decode().rstrip("=")
FILES = [("scan.pdf", b"%PDF-1")]


class FakeParamiko(types.ModuleType):
    """Just enough of paramiko for the code under test."""

    class SSHException(Exception):
        pass

    class AuthenticationException(SSHException):
        pass

    def __init__(self) -> None:
        super().__init__("paramiko")
        self.transport = mock.MagicMock()
        self.transport.get_remote_server_key.return_value.asbytes.return_value = KEY_BYTES
        self.sftp = mock.MagicMock()
        self.sftp.stat.side_effect = FileNotFoundError()
        self.written: dict[str, bytes] = {}

        def open_file(name, mode):
            handle = mock.MagicMock()
            handle.__enter__.return_value = handle
            handle.write.side_effect = lambda data: self.written.__setitem__(name, data)
            self.opened = (name, mode)
            return handle

        self.sftp.open.side_effect = open_file
        self.Transport = mock.MagicMock(return_value=self.transport)
        self.SFTPClient = mock.MagicMock()
        self.SFTPClient.from_transport.return_value = self.sftp
        self.keys_tried: list[str] = []
        for name in ("RSAKey", "Ed25519Key", "ECDSAKey"):
            setattr(self, name, self._key_class(name))

    def _key_class(self, name: str):
        outer = self

        class Key:
            @staticmethod
            def from_private_key(stream, password=None):
                outer.keys_tried.append(name)
                if name != "Ed25519Key":
                    raise FakeParamiko.SSHException("not this key type")
                if password == "wrong":
                    raise FakeParamiko.SSHException("bad passphrase")
                return f"key-from-{name}"

        return Key


def run(fake: FakeParamiko, settings, files=FILES):
    with mock.patch.dict(sys.modules, {"paramiko": fake}):
        return sftp_mod.upload(settings, files)


def S(**kwargs):
    base = {"host": "sftp.example", "username": "u", "password": "s3cret", "host_key_fingerprint": FINGERPRINT}
    base.update(kwargs)
    return sftp_mod.SftpSettings(**base)


class FingerprintTests(unittest.TestCase):
    def test_format(self) -> None:
        self.assertEqual(sftp_mod.fingerprint(KEY_BYTES), FINGERPRINT)
        self.assertTrue(FINGERPRINT.startswith("SHA256:"))
        self.assertNotIn("=", FINGERPRINT)


class UploadTests(unittest.TestCase):
    def test_password_flow(self) -> None:
        fake = FakeParamiko()
        result = run(fake, S(directory="scans"))
        self.assertEqual(result.names, ["scan.pdf"])
        self.assertEqual(result.host_key_fingerprint, FINGERPRINT)
        fake.Transport.assert_called_once_with(("sftp.example", 22))
        fake.transport.auth_password.assert_called_once_with("u", "s3cret")
        fake.sftp.chdir.assert_called_once_with("scans")
        self.assertEqual(fake.written["scan.pdf"], b"%PDF-1")
        self.assertEqual(fake.opened[1], "wx")  # exclusive: never overwrite
        fake.sftp.close.assert_called_once()
        fake.transport.close.assert_called_once()

    def test_key_flow_tries_key_types_and_uses_the_passphrase(self) -> None:
        fake = FakeParamiko()
        run(fake, S(password=None, private_key="PEM", key_passphrase="ok"))
        self.assertEqual(fake.keys_tried, ["RSAKey", "Ed25519Key"])
        fake.transport.auth_publickey.assert_called_once_with("u", "key-from-Ed25519Key")
        fake.transport.auth_password.assert_not_called()

    def test_wrong_key_passphrase(self) -> None:
        with self.assertRaises(UploadError) as ctx:
            run(FakeParamiko(), S(password=None, private_key="PEM", key_passphrase="wrong"))
        self.assertIn("private key", str(ctx.exception))

    def test_changed_host_key_stops_before_any_login(self) -> None:
        fake = FakeParamiko()
        with self.assertRaises(UploadError) as ctx:
            run(fake, S(host_key_fingerprint="SHA256:somethingelse"))
        self.assertIn("identity changed", str(ctx.exception))
        fake.transport.auth_password.assert_not_called()
        fake.transport.auth_publickey.assert_not_called()

    def test_unknown_host_is_refused_without_trust_on_first_use(self) -> None:
        fake = FakeParamiko()
        with self.assertRaises(UploadError) as ctx:
            run(fake, S(host_key_fingerprint=None))
        self.assertIn("not known yet", str(ctx.exception))
        fake.transport.auth_password.assert_not_called()

    def test_trust_on_first_use_returns_the_fingerprint_to_save(self) -> None:
        result = run(FakeParamiko(), S(host_key_fingerprint=None, trust_on_first_use=True))
        self.assertEqual(result.host_key_fingerprint, FINGERPRINT)

    def test_existing_files_are_not_overwritten(self) -> None:
        fake = FakeParamiko()
        taken = {"scan.pdf", "scan-1.pdf"}

        def stat(name):
            if name in taken:
                return object()
            raise FileNotFoundError()

        fake.sftp.stat.side_effect = stat
        self.assertEqual(run(fake, S()).names, ["scan-2.pdf"])

    def test_errno_2_counts_as_missing(self) -> None:
        fake = FakeParamiko()
        error = OSError(2, "No such file")
        fake.sftp.stat.side_effect = error
        self.assertEqual(run(fake, S()).names, ["scan.pdf"])

    def test_auth_failure_has_no_password(self) -> None:
        fake = FakeParamiko()
        fake.transport.auth_password.side_effect = FakeParamiko.AuthenticationException("bad s3cret")
        with self.assertRaises(UploadError) as ctx:
            run(fake, S())
        self.assertIn("refused", str(ctx.exception))
        self.assertNotIn("s3cret", str(ctx.exception))

    def test_missing_remote_folder(self) -> None:
        fake = FakeParamiko()
        fake.sftp.chdir.side_effect = FileNotFoundError()
        with self.assertRaises(UploadError) as ctx:
            run(fake, S(directory="nope"))
        self.assertIn("does not exist", str(ctx.exception))

    def test_connection_error_still_closes_everything(self) -> None:
        fake = FakeParamiko()
        fake.transport.start_client.side_effect = ConnectionRefusedError("refused")
        with self.assertRaises(UploadError):
            run(fake, S())
        fake.transport.close.assert_called_once()

    def test_input_checks_happen_before_connecting(self) -> None:
        fake = FakeParamiko()
        for settings, files in (
            (S(username=""), FILES),
            (S(password=None), FILES),
            (S(host="  "), FILES),
            (S(directory="../x"), FILES),
            (S(), []),
            (S(), [("***", b"x")]),
        ):
            with self.assertRaises(UploadError):
                run(fake, settings, files)
        fake.Transport.assert_not_called()

    def test_hostile_file_names_are_cleaned(self) -> None:
        fake = FakeParamiko()
        used = run(fake, S(), [("../../etc/passwd", b"x")]).names
        self.assertNotIn("/", used[0])
        self.assertNotIn("..", used[0])

    def test_repr_hides_secrets(self) -> None:
        text = repr(S(private_key="PEMSECRET", key_passphrase="pp"))
        for secret in ("s3cret", "PEMSECRET", "pp'"):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
