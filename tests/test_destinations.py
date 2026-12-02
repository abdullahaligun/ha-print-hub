"""Unit tests for saving scans to a folder."""

from __future__ import annotations

import importlib
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
dest = importlib.import_module("print_hub.destinations")

NOW = datetime(2026, 12, 1, 21, 30, 5)


class SaveTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = os.path.realpath(self._tmp.name)
        self.allowed = os.path.join(root, "scans")
        self.other = os.path.join(root, "other")
        os.makedirs(self.allowed)
        os.makedirs(self.other)

    def is_allowed(self, path: str) -> bool:
        return os.path.commonpath([os.path.realpath(path), self.allowed]) == self.allowed

    def save(self, pages, folder=None, **kwargs):
        kwargs.setdefault("extension", "pdf")
        return dest.save_to_folder(pages, folder or self.allowed, self.is_allowed, now=NOW, **kwargs)

    def test_single_page_gets_a_time_stamped_name(self) -> None:
        paths = self.save([b"%PDF-1"])
        self.assertEqual([os.path.basename(p) for p in paths], ["scan-20261201-213005.pdf"])
        self.assertEqual(Path(paths[0]).read_bytes(), b"%PDF-1")

    def test_pages_are_numbered(self) -> None:
        paths = self.save([b"a", b"b"], name="Invoice")
        self.assertEqual([os.path.basename(p) for p in paths], ["Invoice-1.pdf", "Invoice-2.pdf"])

    def test_existing_file_is_never_overwritten(self) -> None:
        first = self.save([b"one"], name="doc")[0]
        second = self.save([b"two"], name="doc")[0]
        third = self.save([b"three"], name="doc")[0]
        self.assertEqual([os.path.basename(p) for p in (first, second, third)], ["doc.pdf", "doc-1.pdf", "doc-2.pdf"])
        self.assertEqual(Path(first).read_bytes(), b"one")

    def test_hostile_names_cannot_leave_the_folder(self) -> None:
        for name in ("../../evil", "..\\..\\evil", "/etc/passwd", "a/b/c", "..", "   ", "x" * 500):
            paths = self.save([b"x"], name=name)
            self.assertEqual(os.path.dirname(paths[0]), self.allowed, name)
            self.assertLessEqual(len(os.path.basename(paths[0])), 90, name)
        self.assertEqual(os.listdir(self.other), [])

    def test_extension_is_cleaned(self) -> None:
        paths = self.save([b"x"], extension=".JPG/../x")
        self.assertTrue(paths[0].endswith(".jpgx"))
        with self.assertRaises(dest.DestinationError):
            self.save([b"x"], extension="//")

    def test_folder_not_allowed(self) -> None:
        with self.assertRaises(dest.DestinationError) as ctx:
            self.save([b"x"], folder=self.other)
        self.assertIn("not allowed", str(ctx.exception))

    def test_dotdot_in_the_folder_cannot_escape(self) -> None:
        with self.assertRaises(dest.DestinationError):
            self.save([b"x"], folder=os.path.join(self.allowed, "..", "other"))
        self.assertEqual(os.listdir(self.other), [])

    def test_symlinked_folder_cannot_escape(self) -> None:
        link = os.path.join(self.allowed, "link")
        try:
            os.symlink(self.other, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("this system does not let us create symlinks")
        with self.assertRaises(dest.DestinationError):
            self.save([b"x"], folder=link)
        self.assertEqual(os.listdir(self.other), [])

    def test_missing_folder_and_file_instead_of_folder(self) -> None:
        with self.assertRaises(dest.DestinationError) as ctx:
            self.save([b"x"], folder=os.path.join(self.allowed, "nope"))
        self.assertIn("does not exist", str(ctx.exception))
        f = os.path.join(self.allowed, "file.txt")
        Path(f).write_bytes(b"x")
        with self.assertRaises(dest.DestinationError):
            self.save([b"x"], folder=f)

    def test_empty_input(self) -> None:
        with self.assertRaises(dest.DestinationError):
            self.save([])
        with self.assertRaises(dest.DestinationError):
            self.save([b""])
        with self.assertRaises(dest.DestinationError):
            self.save([b"x"], folder="  ")

    def test_clean_name(self) -> None:
        self.assertEqual(dest.clean_name("My scan #1!", NOW), "My_scan_1")
        self.assertEqual(dest.clean_name(None, NOW), "scan-20261201-213005")
        self.assertEqual(dest.clean_name("***", NOW), "scan-20261201-213005")


if __name__ == "__main__":
    unittest.main()
