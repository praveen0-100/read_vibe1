"""Pictures taken out of uploaded books: cleaned, shrunk and counted before they are stored."""
from __future__ import annotations

import hashlib
import io
import logging
import re
import uuid

from PIL import Image

from . import blocks

log = logging.getLogger("readvibe.assets")

MAX_SIDE = 1400  # wider than any reading column, even on a sharp screen
MIN_SIDE = 40  # smaller ones are bullets, rules and icons
MAX_PIXELS = 40_000_000  # decoding more than this would not fit in a small server's memory
MAX_SOURCE_BYTES = 40 * 1024 * 1024
MAX_COUNT = 400
MAX_TOTAL_BYTES = 40 * 1024 * 1024  # per book, after shrinking


class AssetSink:
    """Receives raw pictures in reading order and hands finished ones to `store(id, media_type, width, height, data)`."""

    def __init__(self, store):
        self._store = store
        self._seen: dict[str, None] = {}
        self.count = self.total = self.skipped = 0

    @property
    def full(self) -> bool:
        return self.count >= MAX_COUNT or self.total >= MAX_TOTAL_BYTES

    def add(self, raw: bytes, caption: str = "") -> str | None:
        """The block to put in the text, or None when the picture is decoration, repeated, unreadable or over the limit."""
        if not raw or len(raw) > MAX_SOURCE_BYTES:
            return self._skip()
        digest = hashlib.sha1(raw, usedforsecurity=False).hexdigest()
        if digest in self._seen:  # a logo or ornament on every page is shown once
            return None
        self._seen[digest] = None
        if self.full:
            return self._skip()
        try:
            made = _svg(raw) if _is_svg(raw) else _raster(raw)
        except Exception as exc:  # noqa: BLE001 - one damaged picture must not stop a book from importing
            log.info("picture left out: %s", exc)
            return self._skip()
        if made is None:
            return None
        media_type, size, data = made
        asset_id = uuid.uuid4().hex
        self._store(asset_id, media_type, *size, data)
        self.count += 1
        self.total += len(data)
        return blocks.image(asset_id, caption, size)

    def _skip(self) -> None:
        self.skipped += 1


def _is_svg(raw: bytes) -> bool:
    return b"<svg" in raw[:2000].lower() and raw.lstrip()[:1] == b"<"


def _svg(raw: bytes) -> tuple[str, tuple[int, int], bytes] | None:
    if len(raw) > 600_000:
        raise ValueError("SVG too large")
    head = re.search(r"<svg\b[^>]*>", raw.decode("utf-8", errors="ignore"), re.I | re.S)
    if not head:
        raise ValueError("not an SVG")
    box = re.search(r"viewBox\s*=\s*[\"']\s*[-\d.e]+[\s,]+[-\d.e]+[\s,]+([\d.e]+)[\s,]+([\d.e]+)", head.group(0), re.I)
    if box:
        w, h = float(box.group(1)), float(box.group(2))
    else:
        side = lambda name: re.search(rf"\b{name}\s*=\s*[\"']\s*([\d.]+)", head.group(0), re.I)  # noqa: E731
        if not (side("width") and side("height")):
            return "image/svg+xml", (600, 400), raw
        w, h = float(side("width").group(1)), float(side("height").group(1))
    if min(w, h) <= 0:
        raise ValueError("empty SVG")
    scale = min(1, MAX_SIDE / max(w, h))
    return "image/svg+xml", (max(1, round(w * scale)), max(1, round(h * scale))), raw


def _raster(raw: bytes) -> tuple[str, tuple[int, int], bytes] | None:
    with Image.open(io.BytesIO(raw)) as img:
        w, h = img.size
        if min(w, h) < MIN_SIDE or max(w, h) > 14 * min(w, h):  # icons, and rules drawn as pictures
            return None
        if w * h > MAX_PIXELS:
            raise ValueError(f"{w}x{h} is too large to decode")
        img.draft("RGB", (MAX_SIDE, MAX_SIDE))
        alpha = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
        out = img.convert("RGBA" if alpha else "RGB")
    if alpha:  # books assume white paper behind a transparent drawing
        paper = Image.new("RGB", out.size, "white")
        paper.paste(out, mask=out.getchannel("A"))
        out = paper
    out.thumbnail((MAX_SIDE, MAX_SIDE))
    small = out.resize((32, 32))
    if max(hi - lo for lo, hi in small.getextrema()) < 6:  # a plain coloured panel
        return None
    buf = io.BytesIO()
    out.save(buf, "WEBP", quality=82, method=4)
    return "image/webp", out.size, buf.getvalue()
