"""Unit tests for the document converters. Skipped when Pillow or pypdfium2 is missing."""

from __future__ import annotations

import importlib
import importlib.util
import io
import sys
import types
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub

HAVE_LIBS = importlib.util.find_spec("PIL") is not None and importlib.util.find_spec("pypdfium2") is not None


@unittest.skipUnless(HAVE_LIBS, "Pillow and pypdfium2 are not installed")
class ConvertTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.convert = importlib.import_module("print_hub.convert")
        from PIL import Image

        cls.Image = Image

    def _png(self, mode: str = "RGB", size: tuple[int, int] = (40, 20), color=(10, 120, 200)) -> bytes:
        out = io.BytesIO()
        self.Image.new(mode, size, color).save(out, format="PNG")
        return out.getvalue()

    def _pdf(self, pages: int = 2, size: tuple[int, int] = (200, 100)) -> bytes:
        imgs = [self.Image.new("RGB", size, (200, 30 * (i + 1), 80)) for i in range(pages)]
        out = io.BytesIO()
        imgs[0].save(out, format="PDF", save_all=True, append_images=imgs[1:], resolution=72)
        return out.getvalue()

    def test_png_becomes_jpeg(self) -> None:
        jpeg = self.convert.image_to_jpeg(self._png())
        self.assertEqual(jpeg[:3], b"\xff\xd8\xff")
        with self.Image.open(io.BytesIO(jpeg)) as im:
            self.assertEqual(im.size, (40, 20))
            self.assertEqual(im.format, "JPEG")
            self.assertEqual(im.info.get("dpi"), (300, 300))

    def test_transparency_is_flattened_onto_white(self) -> None:
        jpeg = self.convert.image_to_jpeg(self._png("RGBA", color=(255, 0, 0, 0)))  # fully transparent red
        with self.Image.open(io.BytesIO(jpeg)) as im:
            r, g, b = im.convert("RGB").getpixel((5, 5))
            self.assertGreater(min(r, g, b), 245)

    def test_garbage_image_raises(self) -> None:
        with self.assertRaises(self.convert.ConversionError):
            self.convert.image_to_jpeg(b"not an image")

    def test_image_that_is_too_large_raises(self) -> None:
        big = self.Image.new("1", (9000, 9000))  # 81 MP, 1-bit so the PNG is small
        out = io.BytesIO()
        big.save(out, format="PNG")
        with self.assertRaises(self.convert.ConversionError):
            self.convert.image_to_jpeg(out.getvalue())

    def test_pdf_pages_in_order(self) -> None:
        pages = self.convert.pdf_to_jpegs(self._pdf(pages=3), dpi=144)
        self.assertEqual(len(pages), 3)
        for p in pages:
            self.assertEqual(p[:3], b"\xff\xd8\xff")
        with self.Image.open(io.BytesIO(pages[0])) as im:
            self.assertEqual(im.size, (400, 200))  # 200x100 pt at 144 dpi
        colors = [self.Image.open(io.BytesIO(p)).convert("RGB").getpixel((50, 50)) for p in pages]
        reds_greens = [c[1] for c in colors]
        self.assertEqual(reds_greens, sorted(reds_greens))  # green channel grows with the page number

    def test_garbage_pdf_raises(self) -> None:
        with self.assertRaises(self.convert.ConversionError):
            self.convert.pdf_to_jpegs(b"%PDF-1.4 not really")

    def test_too_many_pages_raises(self) -> None:
        with self.assertRaises(self.convert.ConversionError):
            self.convert.pdf_to_jpegs(self._pdf(pages=self.convert.MAX_PAGES + 1), dpi=36)

    def test_huge_page_raises(self) -> None:
        with self.assertRaises(self.convert.ConversionError):
            self.convert.pdf_to_jpegs(self._pdf(pages=1, size=(5000, 5000)), dpi=300)


if __name__ == "__main__":
    unittest.main()
