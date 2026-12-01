"""Unit tests for the upload rules."""

from __future__ import annotations

import asyncio
import importlib
import sys
import types
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
up = importlib.import_module("print_hub.upload")


async def chunked(*parts: bytes):
    for part in parts:
        yield part


def read(chunks, declared=None, limit=1024):
    return asyncio.run(up.read_limited(chunks, declared, limit))


class ParseTests(unittest.TestCase):
    def test_defaults(self) -> None:
        r = up.parse_print_request({})
        self.assertEqual((r.copies, r.color_mode, r.sides, r.orientation, r.job_name, r.device_id), (1, None, None, None, "Print Hub", None))

    def test_all_options(self) -> None:
        r = up.parse_print_request(
            {"copies": "3", "color_mode": "monochrome", "sides": "two-sided-long-edge", "orientation": "landscape", "job_name": "Letter", "device_id": "abc123"}
        )
        self.assertEqual((r.copies, r.color_mode, r.sides, r.orientation, r.job_name, r.device_id), (3, "monochrome", "two-sided-long-edge", "landscape", "Letter", "abc123"))

    def test_bad_values_are_400(self) -> None:
        for query in (
            {"copies": "0"}, {"copies": "100"}, {"copies": "abc"}, {"copies": "1.5"}, {"copies": "-1"},
            {"color_mode": "rainbow"}, {"sides": "x"}, {"orientation": "up"},
            {"device_id": "../x"}, {"device_id": "a b"}, {"device_id": "x" * 65},
        ):
            with self.assertRaises(up.UploadRequestError, msg=str(query)) as ctx:
                up.parse_print_request(query)
            self.assertEqual(ctx.exception.status, 400)

    def test_empty_choices_mean_the_printer_default(self) -> None:
        r = up.parse_print_request({"color_mode": "", "sides": "", "orientation": "", "device_id": "  "})
        self.assertEqual((r.color_mode, r.sides, r.orientation, r.device_id), (None, None, None, None))

    def test_job_name_is_cleaned_and_limited(self) -> None:
        self.assertEqual(up.parse_print_request({"job_name": "a\r\nb\x00c"}).job_name, "a b c")
        self.assertEqual(len(up.parse_print_request({"job_name": "x" * 500}).job_name), 80)
        self.assertEqual(up.parse_print_request({"job_name": "  \n "}).job_name, "Print Hub")


class ReadTests(unittest.TestCase):
    def test_reads_the_whole_body(self) -> None:
        self.assertEqual(read(chunked(b"ab", b"cd"), declared=4), b"abcd")
        self.assertEqual(read(chunked(b"abc")), b"abc")  # chunked upload without a length

    def test_declared_length_over_the_limit_is_refused_before_reading(self) -> None:
        touched = []

        async def spy():
            touched.append(1)
            yield b"x"

        with self.assertRaises(up.UploadRequestError) as ctx:
            read(spy(), declared=5000, limit=1024)
        self.assertEqual(ctx.exception.status, 413)
        self.assertEqual(touched, [])

    def test_a_body_that_grows_past_the_limit_is_cut_off(self) -> None:
        seen = []

        async def endless():
            for _ in range(1000):
                seen.append(1)
                yield b"x" * 100

        with self.assertRaises(up.UploadRequestError) as ctx:
            read(endless(), declared=None, limit=1024)
        self.assertEqual(ctx.exception.status, 413)
        self.assertLess(len(seen), 20)  # stopped early, did not read the lot

    def test_a_lying_content_length(self) -> None:
        with self.assertRaises(up.UploadRequestError) as ctx:
            read(chunked(b"abcdef"), declared=3)
        self.assertEqual(ctx.exception.status, 400)

    def test_empty_body(self) -> None:
        for body in (chunked(), chunked(b"")):
            with self.assertRaises(up.UploadRequestError) as ctx:
                read(body)
            self.assertEqual(ctx.exception.status, 400)

    def test_exactly_at_the_limit_is_fine(self) -> None:
        self.assertEqual(len(read(chunked(b"x" * 1024), declared=1024, limit=1024)), 1024)

    def test_default_limit_matches_the_file_reader(self) -> None:
        files = importlib.import_module("print_hub.files")
        self.assertEqual(up.MAX_BYTES, files.MAX_BYTES)


class LengthTests(unittest.TestCase):
    def test_parse_length(self) -> None:
        self.assertEqual(up.parse_length("123"), 123)
        self.assertEqual(up.parse_length(" 7 "), 7)
        for bad in (None, "", "abc", "-1", "1.5", "1e3"):
            self.assertIsNone(up.parse_length(bad), bad)


if __name__ == "__main__":
    unittest.main()
