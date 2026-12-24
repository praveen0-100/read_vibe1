"""Tables and pictures of a PDF page, put into its text at the place where they are printed."""
from __future__ import annotations

import logging
import re

from . import blocks
from .assets import MAX_PIXELS, AssetSink

log = logging.getLogger("readvibe.pdf_layout")

MAX_TABLE_PAGES = 200  # finding tables is slow; a book with more ruled pages than this keeps the rest as text
MIN_RULES = 6  # a page with fewer drawn lines than this has no ruled table


class PageScan:
    """What pypdf meets while it reads one page: where the text sits, where pictures are painted, how many lines are drawn."""

    def __init__(self):
        self.text: list[tuple[float, str]] = []  # (height on the page, words)
        self.images: list[tuple[str, float, float, float]] = []  # (name, bottom, width, height)
        self.rules = 0

    def on_text(self, text, cm, tm, _font, _size):
        if text and text.strip():
            self.text.append((tm[4] * cm[1] + tm[5] * cm[3] + cm[5], text))

    def on_operator(self, op, args, cm, _tm):
        if op == b"Do" and args:
            width = (cm[0] ** 2 + cm[1] ** 2) ** 0.5
            height = (cm[2] ** 2 + cm[3] ** 2) ** 0.5
            self.images.append((str(args[0]), min(cm[5], cm[5] + cm[3]), width, height))
        elif op in (b"re", b"l"):
            self.rules += 1


def _next_line(scan: PageScan, bottom: float) -> str:
    """The first words printed below a height, as they appear in the page text."""
    below = [(y, t) for y, t in scan.text if y < bottom - 1]
    if not below:
        return ""
    y = max(b[0] for b in below)
    return re.sub(r"\s+", " ", "".join(t for h, t in below if abs(h - y) < 2)).strip()


def place(text: str, line: str, block: str) -> str:
    """Put `block` on its own above the line that starts with `line`; at the end when there is no such line."""
    words = [re.escape(w) for w in line.split()[:6]]
    hit = re.search(r"(?m)^[ \t]*" + r"\s+".join(words), text) if words else None
    if hit is None:
        return f"{text.rstrip()}\n\n{block}\n\n"
    return f"{text[:hit.start()].rstrip()}\n\n{block}\n\n{text[hit.start():].lstrip()}"


def add_images(page, text: str, scan: PageScan, sink: AssetSink) -> str:
    if not scan.images or sink.full:
        return text
    try:
        area = float(page.mediabox.width) * float(page.mediabox.height)
        objects = (page["/Resources"].get_object().get("/XObject") or {}).get_object()
    except Exception:  # noqa: BLE001 - a page without usable resources simply has no pictures
        return text
    drawn = set()
    for name, bottom, width, height in scan.images:
        if name in drawn or name not in objects or sink.full:
            continue
        drawn.add(name)
        try:
            source = objects[name].get_object()
            if source.get("/Subtype") != "/Image" or source.get("/ImageMask"):
                continue
            if int(source.get("/Width", 0)) * int(source.get("/Height", 0)) > MAX_PIXELS:
                continue
            if width < 28 or height < 28:  # smaller than about a centimetre on paper: an icon
                continue
            if area and width * height > 0.8 * area and len(text.split()) >= 20:  # the page's own background or scan
                continue
            block = sink.add(page.images[name].data)
        except Exception as exc:  # noqa: BLE001 - an exotic colour space must not stop the import
            log.info("picture on a page left out: %s", exc)
            continue
        if block:
            text = place(text, _next_line(scan, bottom), block)
    return text


def text_with_tables(plumber_page) -> str | None:
    """The page's text with its ruled tables as table blocks. None when the page has no table that can be trusted."""
    page = plumber_page
    found = []
    words = None
    for table in sorted(page.find_tables(), key=lambda t: t.bbox[1]):
        rows = [[" ".join((c or "").split()) for c in row] for row in table.extract()]
        cells = [c for row in rows for c in row]
        filled = [c for c in cells if c]
        if not filled or len(filled) < 0.4 * len(cells) or sum(map(len, filled)) / len(filled) > 160:
            continue
        block = blocks.table(rows)
        x0, top, x1, bottom = table.bbox
        if not block or (found and top < found[-1][1] - 1):
            continue
        words = words if words is not None else page.extract_words()
        if any(top < (w["top"] + w["bottom"]) / 2 < bottom and (w["x1"] < x0 - 3 or w["x0"] > x1 + 3) for w in words):
            continue  # text runs beside it, so cutting the page here would lose words
        found.append((top, bottom, block))
    if not found:
        return None
    left, at, right, end = page.bbox
    parts = []
    for top, bottom, block in found:
        if top - at > 4:
            parts.append(page.crop((left, at, right, max(at + 1, top))).extract_text() or "")
        parts.append(block)
        at = min(end, max(at, bottom))
    if end - at > 4:
        parts.append(page.crop((left, at, right, end)).extract_text() or "")
    return "\n\n".join(p for p in parts if p.strip())
