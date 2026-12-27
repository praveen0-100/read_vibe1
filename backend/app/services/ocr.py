"""Optional OCR for scanned PDFs.

ReadVibe needs no OCR engine to run. When the server has Tesseract (`pytesseract` + the `tesseract` binary) and
`pypdfium2` for rendering pages, scanned PDFs are recognised page by page; otherwise the importer reports exactly what is
missing instead of failing mysteriously. Tests (and deployments with another engine) can plug one in with `set_engine`.
"""
from __future__ import annotations

import io
import logging
import os
import shutil
import threading
from collections.abc import Callable

from ..config import get_settings

log = logging.getLogger("readvibe.ocr")

RENDER_SCALE = 2.0  # ~144 dpi: readable for Tesseract without exploding memory
MAX_SIDE = 3000  # pixels: a poster-sized page is rendered smaller instead of taking all the memory
PAGE_TIMEOUT = 180  # seconds; generous, a free server runs on a fraction of a CPU core
_one_at_a_time = threading.Semaphore(1)  # recognition is the heaviest work the server does: two scans never run together

# engine(pdf_source, max_pages, languages) -> one text per page, None for a page that could not be read
Engine = Callable[[object, int, str], list[str | None]]
_engine: Engine | None = None


def set_engine(engine: Engine | None) -> None:
    global _engine
    _engine = engine


def _tesseract_ready() -> bool:
    try:
        import pypdfium2  # noqa: F401
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return shutil.which("tesseract") is not None


def max_pages() -> int:
    return max(1, get_settings().ocr_max_pages)


def _languages(wanted: str) -> str:
    import pytesseract

    installed = set(pytesseract.get_languages(config=""))
    chosen = [code for code in wanted.split("+") if code in installed]
    if not chosen:
        raise RuntimeError(f"Tesseract has none of the languages {wanted}")
    return "+".join(chosen)


def available() -> bool:
    return _engine is not None or _tesseract_ready()


def missing_reason() -> str:
    return (
        "This PDF has no selectable text (it looks like a scanned image), and this server has no OCR engine. "
        "Install Tesseract and `pip install pytesseract pypdfium2` on the server to import scanned PDFs, "
        "or run OCR on the file first and upload the result."
    )


def _tesseract_engine(source, max_pages: int, languages: str) -> list[str | None]:
    import pypdfium2 as pdfium
    import pytesseract

    os.environ.setdefault("OMP_THREAD_LIMIT", "1")  # Tesseract's own threads only slow it down on a small server
    languages = _languages(languages)
    pdf = pdfium.PdfDocument(io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else str(source))
    pages: list[str | None] = []
    try:
        for i in range(min(len(pdf), max_pages)):
            page = pdf[i]
            scale = min(RENDER_SCALE, MAX_SIDE / max(page.get_size()))
            image = page.render(scale=scale, grayscale=True).to_pil()
            page.close()
            try:
                pages.append(pytesseract.image_to_string(image, lang=languages, timeout=PAGE_TIMEOUT) or "")
            except RuntimeError as exc:  # this page took too long; the others may be fine
                log.warning("OCR gave up on page %d: %s", i + 1, exc)
                pages.append(None)
    finally:
        pdf.close()
    return pages


def recognize(source, languages: str | None = None) -> list[str | None] | None:
    """Per-page text for a scanned PDF, or None when no engine is available or recognition failed."""
    engine = _engine or (_tesseract_engine if _tesseract_ready() else None)
    if engine is None:
        return None
    try:
        with _one_at_a_time:
            return engine(source, max_pages(), languages or get_settings().ocr_languages)
    except Exception as exc:  # noqa: BLE001 - OCR problems must surface as a clear import error, not a 500
        log.warning("OCR failed: %s", exc)
        return None
