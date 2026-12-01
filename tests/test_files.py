"""Unit tests for reading documents safely."""

from __future__ import annotations

import importlib
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
files = importlib.import_module("print_hub.files")
flow = importlib.import_module("print_hub.print_flow")


class ReadDocumentTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.realpath(self._tmp.name)
        self.allowed = os.path.join(self.root, "allowed")
        self.other = os.path.join(self.root, "other")
        os.makedirs(self.allowed)
        os.makedirs(self.other)

    def is_allowed(self, path: str) -> bool:
        return os.path.commonpath([os.path.realpath(path), self.allowed]) == self.allowed

    def write(self, folder: str, name: str, data: bytes) -> str:
        p = os.path.join(folder, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_reads_an_allowed_file(self) -> None:
        p = self.write(self.allowed, "a.pdf", b"%PDF-1.7 hello")
        self.assertEqual(files.read_document(p, self.is_allowed), b"%PDF-1.7 hello")

    def test_file_outside_the_allowed_folder_is_refused(self) -> None:
        p = self.write(self.other, "secret.txt", b"secret")
        with self.assertRaises(flow.PrintFileError) as ctx:
            files.read_document(p, self.is_allowed)
        self.assertIn("not allowed", str(ctx.exception))

    def test_dotdot_cannot_escape(self) -> None:
        self.write(self.other, "secret.txt", b"secret")
        sneaky = os.path.join(self.allowed, "..", "other", "secret.txt")
        with self.assertRaises(flow.PrintFileError):
            files.read_document(sneaky, self.is_allowed)

    def test_symlink_cannot_escape(self) -> None:
        target = self.write(self.other, "secret.txt", b"secret")
        link = os.path.join(self.allowed, "link.txt")
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("this system does not let us create symlinks")
        with self.assertRaises(flow.PrintFileError):
            files.read_document(link, self.is_allowed)

    def test_missing_file(self) -> None:
        with self.assertRaises(flow.PrintFileError) as ctx:
            files.read_document(os.path.join(self.allowed, "nope.pdf"), self.is_allowed)
        self.assertIn("not found", str(ctx.exception))

    def test_directory(self) -> None:
        with self.assertRaises(flow.PrintFileError) as ctx:
            files.read_document(self.allowed, self.is_allowed)
        self.assertIn("not a file", str(ctx.exception))

    def test_empty_file(self) -> None:
        p = self.write(self.allowed, "empty.pdf", b"")
        with self.assertRaises(flow.PrintFileError) as ctx:
            files.read_document(p, self.is_allowed)
        self.assertIn("empty", str(ctx.exception))

    def test_too_large(self) -> None:
        p = self.write(self.allowed, "big.pdf", b"x" * 2048)
        with self.assertRaises(flow.PrintFileError) as ctx:
            files.read_document(p, self.is_allowed, max_bytes=1024)
        self.assertIn("too large", str(ctx.exception))

    def test_exactly_at_the_limit_is_fine(self) -> None:
        p = self.write(self.allowed, "ok.bin", b"x" * 1024)
        self.assertEqual(len(files.read_document(p, self.is_allowed, max_bytes=1024)), 1024)

    def test_blank_path(self) -> None:
        for bad in ("", "   "):
            with self.assertRaises(flow.PrintFileError):
                files.read_document(bad, self.is_allowed)

    def test_allow_check_sees_the_resolved_path(self) -> None:
        seen: list[str] = []

        def spy(path: str) -> bool:
            seen.append(path)
            return True

        p = self.write(self.allowed, "a.pdf", b"x")
        files.read_document(os.path.join(self.allowed, "..", "allowed", "a.pdf"), spy)
        self.assertEqual(seen, [os.path.realpath(p)])


if __name__ == "__main__":
    unittest.main()
