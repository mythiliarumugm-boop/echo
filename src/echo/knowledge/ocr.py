"""Text recognition for scanned / image-only PDF pages, using Windows' built-in OCR.

Local and free: Windows.Media.Ocr (the OCR inside Windows) via the `winrt` packages,
with pypdfium2 rendering each page to an image. Works well on printed text such as
lecture slides; handwriting comes out poorly, so pages with too little recognised
text are dropped rather than indexed as noise.
"""

from __future__ import annotations

import asyncio
import logging
from functools import lru_cache
from pathlib import Path

log = logging.getLogger(__name__)

MIN_CHARS = 20      # less than this on a page = noise (handwriting, a photo), not text
RENDER_SCALE = 1.5  # ~108 dpi: enough for slide text, light on memory
MAX_SIDE = 2200     # never render a page bigger than this (pixels)

_enabled = True


def set_enabled(enabled: bool) -> None:
    global _enabled
    _enabled = enabled


@lru_cache(maxsize=1)
def _engine():
    try:
        from winrt.windows.media.ocr import OcrEngine

        return OcrEngine.try_create_from_user_profile_languages()
    except Exception as exc:  # not Windows, or the winrt packages aren't installed
        log.info("Windows OCR unavailable: %s", exc)
        return None


def available() -> bool:
    return _enabled and _engine() is not None


async def _recognise(image) -> str:
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.storage.streams import DataWriter

    image = image.convert("RGBA")
    width, height = image.size
    writer = DataWriter()
    writer.write_bytes(image.tobytes())
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        writer.detach_buffer(), BitmapPixelFormat.RGBA8, width, height,
        BitmapAlphaMode.PREMULTIPLIED)
    return (await _engine().recognize_async(bitmap)).text


def ocr_pdf_pages(path: Path, page_numbers: list[int], max_pages: int = 200) -> dict[int, str]:
    """{page number (1-based): recognised text} for the given pages that yield real text."""
    if not available() or not page_numbers:
        return {}
    import pypdfium2 as pdfium

    found: dict[int, str] = {}
    doc = pdfium.PdfDocument(str(path))
    try:
        for number in page_numbers[:max_pages]:
            page = None
            try:
                page = doc[number - 1]
                width, height = page.get_size()
                scale = min(RENDER_SCALE, MAX_SIDE / max(width, height, 1))
                image = page.render(scale=scale).to_pil()
                text = " ".join(asyncio.run(_recognise(image)).split())
                del image  # free each page straight away: this PC is often short on memory
            except Exception as exc:  # one bad page shouldn't lose the whole file
                log.info("OCR failed on %s page %d: %s", path.name, number, exc)
                continue
            finally:
                if page is not None:
                    page.close()
            if len(text) >= MIN_CHARS:
                found[number] = text
    finally:
        doc.close()
    return found
