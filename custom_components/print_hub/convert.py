"""Convert documents to JPEG pages so printers that do not take PDF can print them.

CPU-bound and blocking: call from an executor, never from the event loop.
Pillow ships with Home Assistant; pypdfium2 is declared in the manifest.
"""

from __future__ import annotations

import io

DEFAULT_DPI = 300
JPEG_QUALITY = 90
MAX_PAGES = 50
MAX_PIXELS = 60_000_000  # about A3 at 300 dpi; protects against decompression bombs


class ConversionError(Exception):
    """The document could not be converted."""


def _to_rgb(image):  # noqa: ANN001 - PIL.Image.Image, imported lazily
    """Flatten transparency onto white and return an RGB image."""
    from PIL import Image

    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return image.convert("RGB")


def _to_jpeg(image, dpi: int) -> bytes:  # noqa: ANN001
    out = io.BytesIO()
    _to_rgb(image).save(out, format="JPEG", quality=JPEG_QUALITY, dpi=(dpi, dpi))
    return out.getvalue()


def image_to_jpeg(data: bytes, dpi: int = DEFAULT_DPI) -> bytes:
    """Convert a PNG (or any image Pillow reads) to one JPEG."""
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ConversionError("image is too large")
            image.load()
            return _to_jpeg(image, dpi)
    except ConversionError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as err:
        raise ConversionError(f"cannot read the image: {err}") from err


def pdf_to_jpegs(data: bytes, dpi: int = DEFAULT_DPI) -> list[bytes]:
    """Render every page of a PDF to a JPEG, in order."""
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(data)
    except Exception as err:  # noqa: BLE001 - pypdfium2 raises PdfiumError and friends
        raise ConversionError(f"cannot read the PDF: {err}") from err

    try:
        if len(pdf) == 0:
            raise ConversionError("the PDF has no pages")
        if len(pdf) > MAX_PAGES:
            raise ConversionError(f"the PDF has {len(pdf)} pages; the limit is {MAX_PAGES}")
        scale = dpi / 72
        pages: list[bytes] = []
        for index in range(len(pdf)):
            page = pdf[index]
            try:
                width, height = page.get_size()
                if width * scale * height * scale > MAX_PIXELS:
                    raise ConversionError(f"page {index + 1} is too large to render")
                bitmap = page.render(scale=scale)
                pages.append(_to_jpeg(bitmap.to_pil(), dpi))
            finally:
                page.close()
        return pages
    except ConversionError:
        raise
    except Exception as err:  # noqa: BLE001
        raise ConversionError(f"cannot render the PDF: {err}") from err
    finally:
        pdf.close()
