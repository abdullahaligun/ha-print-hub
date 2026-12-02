"""End-to-end SFTP test: our upload against a real paramiko SFTP server on 127.0.0.1.

Skipped when paramiko is not installed. Nothing leaves this computer.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import socket
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub

HAVE = importlib.util.find_spec("paramiko") is not None
if HAVE:
    import paramiko

    sftp_mod = importlib.import_module("print_hub.sftp_upload")
    UploadError = importlib.import_module("print_hub.ftp_upload").UploadError

    class _Auth(paramiko.ServerInterface):
        def check_auth_password(self, username, password):
            return paramiko.AUTH_SUCCESSFUL if (username, password) == ("u", "pw") else paramiko.AUTH_FAILED

        def get_allowed_auths(self, username):
            return "password"

        def check_channel_request(self, kind, chanid):
            return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    class _Handle(paramiko.SFTPHandle):
        def stat(self):
            try:
                return paramiko.SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))
            except OSError as err:
                return paramiko.SFTPServer.convert_errno(err.errno)

        def chattr(self, attr):
            return paramiko.SFTP_OK

    class _Files(paramiko.SFTPServerInterface):
        ROOT = ""

        def _real(self, path):
            return os.path.normpath(self.ROOT + os.sep + path.lstrip("/"))

        def canonicalize(self, path):
            return "/" + os.path.relpath(self._real(path), self.ROOT).replace("\\", "/").lstrip(".") if path not in ("", "/", ".") else "/"

        def stat(self, path):
            try:
                return paramiko.SFTPAttributes.from_stat(os.stat(self._real(path)))
            except OSError as err:
                return paramiko.SFTPServer.convert_errno(err.errno)

        lstat = stat

        def list_folder(self, path):
            try:
                return [paramiko.SFTPAttributes.from_stat(os.stat(os.path.join(self._real(path), n)), n) for n in os.listdir(self._real(path))]
            except OSError as err:
                return paramiko.SFTPServer.convert_errno(err.errno)

        def open(self, path, flags, attr):
            try:
                binary = getattr(os, "O_BINARY", 0)
                fd = os.open(self._real(path), flags | binary, 0o666)
            except OSError as err:
                return paramiko.SFTPServer.convert_errno(err.errno)
            handle = _Handle(flags)
            mode = "wb" if flags & os.O_WRONLY else "r+b" if flags & os.O_RDWR else "rb"
            handle.filename = self._real(path)
            f = os.fdopen(fd, mode)
            handle.readfile = f
            handle.writefile = f
            return handle

        def remove(self, path):
            os.remove(self._real(path))
            return paramiko.SFTP_OK


@unittest.skipUnless(HAVE, "paramiko is not installed")
class RealSftpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = os.path.realpath(cls.tmp.name)
        os.makedirs(os.path.join(cls.root, "scans"))
        _Files.ROOT = cls.root
        cls.host_key = paramiko.RSAKey.generate(2048)
        cls.fingerprint = sftp_mod.fingerprint(cls.host_key.asbytes())
        cls.sock = socket.socket()
        cls.sock.bind(("127.0.0.1", 0))
        cls.sock.listen(8)
        cls.port = cls.sock.getsockname()[1]
        cls.stop = False
        cls.thread = threading.Thread(target=cls._serve, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.stop = True
        cls.sock.close()
        cls.tmp.cleanup()

    @classmethod
    def _serve(cls) -> None:
        while not cls.stop:
            try:
                conn, _ = cls.sock.accept()
            except OSError:
                return
            transport = paramiko.Transport(conn)
            transport.add_server_key(cls.host_key)
            transport.set_subsystem_handler("sftp", paramiko.SFTPServer, _Files)
            try:
                transport.start_server(server=_Auth())
            except Exception:  # noqa: BLE001 - a client may hang up during the handshake
                continue

    def settings(self, **kwargs):
        base = {"host": "127.0.0.1", "port": self.port, "username": "u", "password": "pw", "host_key_fingerprint": self.fingerprint, "directory": "scans", "timeout": 10}
        base.update(kwargs)
        return sftp_mod.SftpSettings(**base)

    def test_upload_writes_the_file(self) -> None:
        result = sftp_mod.upload(self.settings(), [("real-1.pdf", b"%PDF-real")])
        self.assertEqual(result.names, ["real-1.pdf"])
        self.assertEqual(result.host_key_fingerprint, self.fingerprint)
        self.assertEqual((Path(self.root) / "scans" / "real-1.pdf").read_bytes(), b"%PDF-real")

    def test_second_upload_does_not_overwrite(self) -> None:
        sftp_mod.upload(self.settings(), [("same.pdf", b"one")])
        result = sftp_mod.upload(self.settings(), [("same.pdf", b"two")])
        self.assertEqual(result.names, ["same-1.pdf"])
        self.assertEqual((Path(self.root) / "scans" / "same.pdf").read_bytes(), b"one")
        self.assertEqual((Path(self.root) / "scans" / "same-1.pdf").read_bytes(), b"two")

    def test_wrong_host_key_stops_the_upload(self) -> None:
        with self.assertRaises(UploadError) as ctx:
            sftp_mod.upload(self.settings(host_key_fingerprint="SHA256:wrong"), [("never.pdf", b"x")])
        self.assertIn("identity changed", str(ctx.exception))
        self.assertFalse((Path(self.root) / "scans" / "never.pdf").exists())

    def test_wrong_password(self) -> None:
        with self.assertRaises(UploadError) as ctx:
            sftp_mod.upload(self.settings(password="nope"), [("x.pdf", b"x")])
        self.assertIn("refused", str(ctx.exception))
        self.assertNotIn("nope", str(ctx.exception))

    def test_first_use_trust_returns_the_fingerprint(self) -> None:
        result = sftp_mod.upload(self.settings(host_key_fingerprint=None, trust_on_first_use=True), [("tofu.pdf", b"x")])
        self.assertEqual(result.host_key_fingerprint, self.fingerprint)

    def test_unknown_host_is_refused_by_default(self) -> None:
        with self.assertRaises(UploadError):
            sftp_mod.upload(self.settings(host_key_fingerprint=None), [("x.pdf", b"x")])

    def test_missing_remote_folder(self) -> None:
        with self.assertRaises(UploadError):
            sftp_mod.upload(self.settings(directory="does-not-exist"), [("x.pdf", b"x")])


if __name__ == "__main__":
    unittest.main()
