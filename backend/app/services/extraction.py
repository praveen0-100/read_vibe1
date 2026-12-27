"""Text extraction and chapter segmentation for PDF, EPUB, DOCX, PPTX, ODT, TXT, Markdown, CSV and HTML."""
from __future__ import annotations

import base64
import io
import posixpath
import html
import re
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import unquote
from xml.etree import ElementTree

from . import blocks, mathtext, pdf_layout
from .assets import MAX_SOURCE_BYTES, AssetSink

SUPPORTED_FORMATS = {"pdf", "epub", "docx", "pptx", "odt", "txt", "md", "markdown", "html", "htm", "rtf", "csv", "xml", "json", "yaml", "yml", "log", "tex", "rst"}

_CHAPTER_RE = re.compile(
    r"^\s*(?:(?:chapter|part|book|section)\s+(?:[0-9]+|[ivxlcdm]+|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)\b.{0,80}"
    # "Chapter N" in Indian languages: Tamil, Telugu, Malayalam, Kannada, Hindi/Marathi, Bengali, Gujarati, Punjabi, Odia, Urdu
    r"|(?:அத்தியாயம்|பாகம்|பகுதி|అధ్యాయం|భాగం|അധ്യായം|ഭാഗം|ಅಧ್ಯಾಯ|ಭಾಗ|अध्याय|भाग|অধ্যায়|પ્રકરણ|ਅਧਿਆਇ|ଅଧ୍ୟାୟ|باب|فصل)"
    r"\s*[0-9०-९০-৯੦-੯૦-૯௦-௯౦-౯೦-೯൦-൯]+.{0,80}"
    r"|(?:abstract|introduction|background|related work|literature review|methodology|methods|results|discussion|"
    r"conclusions?|references|acknowledg(?:e)?ments|prologue|epilogue|preface|foreword|appendix(?:\s+[a-z0-9]+)?)\s*$"
    r"|[0-9]{1,2}\.?\s+[A-Z][A-Za-z ,:'&-]{2,70}$)",
    re.IGNORECASE,
)
_MD_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*#*\s*$")
TARGET_SECTION_WORDS = 2200
# Uploads may be up to 5 GB (mostly images/scans in big files). Readable text is capped so a single
# document stays responsive in the reader, search and AI tools.
MAX_TEXT_CHARS = 30_000_000
MAX_TEXT_BYTES = 32 * 1024 * 1024  # ~5M words — far beyond any book (War and Peace is ~3 MB)


def _binary(src):
    """Binary readers accept either raw bytes or a filesystem path (streams large files from disk)."""
    return io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else str(src)


def _text_bytes(src) -> tuple[bytes, bool]:
    if isinstance(src, (bytes, bytearray)):
        return bytes(src[:MAX_TEXT_BYTES]), len(src) > MAX_TEXT_BYTES
    with open(src, "rb") as fh:
        data = fh.read(MAX_TEXT_BYTES + 1)
    return data[:MAX_TEXT_BYTES], len(data) > MAX_TEXT_BYTES


class ExtractionError(Exception):
    pass


@dataclass
class ExtractedChapter:
    title: str
    content: str
    page_start: int | None = None
    page_end: int | None = None
    paragraph_pages: list[int] | None = None

    @property
    def word_count(self) -> int:
        return len(blocks.flat(self.content).split())


@dataclass
class ExtractedDocument:
    title: str | None = None
    author: str | None = None
    chapters: list[ExtractedChapter] = field(default_factory=list)
    truncated: bool = False
    ocr_note: str = ""  # which scanned pages were not read, if any
    ocr: bool = False  # text was recognised from page images, so it may contain recognition errors

    @property
    def word_count(self) -> int:
        return sum(c.word_count for c in self.chapters)


# ─── Text cleanup ─────────────────────────────────────────────────────────────
def normalize_paragraphs(text: str) -> str:
    """Join hard-wrapped lines into paragraphs and normalise whitespace."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00ad", "")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # de-hyphenate line breaks
    pieces = re.split(r"\n\s*\n", text)
    paragraphs: list[str] = []
    for block in pieces:
        if blocks.kind(block) != "text":  # a table keeps its lines
            paragraphs.append(re.sub(r" *\n *", "\n", block.strip()))
            continue
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        merged = lines[0]
        for ln in lines[1:]:
            # keep list items / headings on their own line
            if re.match(r"^([-*•]|\d+[.)])\s", ln) or (len(ln) < 60 and ln.isupper()):
                paragraphs.append(merged)
                merged = ln
            else:
                merged += " " + ln
        paragraphs.append(merged)
    return "\n\n".join(p for p in paragraphs if p)


def _is_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 90 or blocks.kind(s) != "text":
        return False
    if _CHAPTER_RE.match(s):
        return True
    words = s.split()
    return 1 <= len(words) <= 8 and s.isupper() and any(c.isalpha() for c in s) and not s.endswith((".", ","))


def split_into_chapters(text: str, fallback_title: str = "Section") -> list[ExtractedChapter]:
    """Split plain text into chapters using heading heuristics, falling back to word-count sections."""
    text = normalize_paragraphs(re.sub(r"(?m)^(#{1,3}\s+\S.*)$", r"\n\1\n", text))  # a heading line directly above its text still splits
    paragraphs = [p for p in text.split("\n\n") if p.strip()]
    chapters: list[ExtractedChapter] = []
    current_title: str | None = None
    marked = False  # the open chapter starts with a "# Heading", which says plainly that a chapter begins
    asked: list[bool] = []
    buffer: list[str] = []

    def flush():
        body = "\n\n".join(buffer).strip()
        if body:
            chapters.append(ExtractedChapter(current_title or fallback_title, body))
            asked.append(marked)

    for para in paragraphs:
        md = _MD_HEADING_RE.match(para)
        heading = md.group(2) if md else (para if _is_heading(para) else None)
        if heading:
            if buffer:
                flush()
                buffer = []
            elif current_title and not chapters:
                # consecutive headings: combine ("CHAPTER ONE" + "The Beginning")
                heading = f"{current_title} · {heading}"
            current_title = heading.strip().strip("#").strip()
            marked = bool(md) and len(md.group(1)) == 1
            continue
        buffer.append(para)
    flush()

    if len(chapters) <= 1:
        return _chunk_by_words("\n\n".join(paragraphs), chapters[0].title if chapters else fallback_title)
    # merge tiny chapters into the previous one, unless the author marked them as chapters
    merged: list[ExtractedChapter] = []
    for ch, keep in zip(chapters, asked):
        if merged and ch.word_count < 40 and not keep:
            merged[-1].content += "\n\n" + ch.title + "\n\n" + ch.content
        else:
            merged.append(ch)
    return _split_oversized(merged)


def _chunk_by_words(text: str, base_title: str) -> list[ExtractedChapter]:
    paragraphs = [p for p in text.split("\n\n") if p.strip()]
    if not paragraphs:
        return []
    total = sum(len(p.split()) for p in paragraphs)
    if total <= TARGET_SECTION_WORDS * 1.3:
        return [ExtractedChapter(base_title if base_title != "Section" else "Full text", "\n\n".join(paragraphs))]
    sections: list[ExtractedChapter] = []
    buf: list[str] = []
    count = 0
    for p in paragraphs:
        buf.append(p)
        count += len(p.split())
        if count >= TARGET_SECTION_WORDS:
            sections.append(ExtractedChapter(_auto_title(buf, len(sections) + 1), "\n\n".join(buf)))
            buf, count = [], 0
    if buf:
        if sections and count < TARGET_SECTION_WORDS * 0.3:
            sections[-1].content += "\n\n" + "\n\n".join(buf)
        else:
            sections.append(ExtractedChapter(_auto_title(buf, len(sections) + 1), "\n\n".join(buf)))
    return sections


def _split_oversized(chapters: list[ExtractedChapter]) -> list[ExtractedChapter]:
    out: list[ExtractedChapter] = []
    for ch in chapters:
        if ch.word_count > TARGET_SECTION_WORDS * 4:
            parts = _chunk_by_words(ch.content, ch.title)
            for i, part in enumerate(parts, 1):
                out.append(ExtractedChapter(f"{ch.title} ({i}/{len(parts)})", part.content))
        else:
            out.append(ch)
    return out


def _auto_title(paragraphs: list[str], n: int) -> str:
    opening = next((p for p in paragraphs if blocks.kind(p) == "text"), "")
    first = re.split(r"(?<=[.!?])\s", opening.strip(), maxsplit=1)[0]
    words = first.split()[:7]
    snippet = " ".join(words).rstrip(",;:")
    return f"Part {n} · {snippet}{'…' if len(first.split()) > 7 else ''}"


# ─── Format readers ───────────────────────────────────────────────────────────
class _HTMLText(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "blockquote"}

    def __init__(self, on_image=None):
        """`on_image(src, alt)` returns the block for a picture, or None to leave it out."""
        super().__init__()
        self.on_image = on_image
        self.tables: list[list[list[str]]] = []  # open tables, innermost last; each is rows of cells
        self.math: ElementTree.TreeBuilder | None = None
        self.math_block = False
        self.math_depth = 0
        self.span = 0  # empty cells still owed after the open cell (colspan)
        self.parts: list[str] = []
        self.skip = 0
        self.headings: list[str] = []
        self._in_heading = False
        self._heading_buf: list[str] = []

    def _add(self, text: str) -> None:
        if self.tables and self.tables[-1] and self.tables[-1][-1]:
            self.tables[-1][-1][-1] += text
        else:
            self.parts.append(text)

    def _block(self, block: str | None) -> None:
        if block:  # straight into the text: a table cell holds words only, so its picture goes above the table
            self.parts.append(f"\n\n{block}\n\n")

    def _end_cell(self) -> None:
        if self.span:  # the words belong to the first of the joined cells
            self.tables[-1][-1].extend([""] * self.span)
            self.span = 0

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if self.math is not None or tag not in ("img", "image", "br", "hr", "input", "meta", "link", "col"):
            self.handle_endtag(tag)

    def _end_table(self) -> None:
        rows = self.tables.pop()
        cells = [" ".join(c.split()) for r in rows for c in r]
        filled = [c for c in cells if c]
        block = blocks.table([[c.replace("## ", "") for c in r] for r in rows]) if filled and sum(map(len, filled)) / len(filled) <= 200 else None
        if self.tables:  # a table inside a cell
            self._add(" " + " ".join(filled) + " ")
        elif block:
            self._block(block)
        else:  # a table used for page layout: its cells are ordinary text
            self.parts.append("\n\n" + "\n\n".join(re.sub(r"[ \t]*\n[ \t]*", "\n", c.strip()) for r in rows for c in r if c.strip()) + "\n\n")

    def handle_starttag(self, tag, attrs):
        if self.math is not None:
            self.math.start(tag.split(":")[-1], dict((k, v or "") for k, v in attrs))
            self.math_depth += 1
            return
        if not self.skip:
            given = dict(attrs)
            if tag.split(":")[-1] == "math":
                self.math, self.math_depth = ElementTree.TreeBuilder(), 1
                self.math_block = given.get("display") == "block" or given.get("mode") == "display"
                self.math.start("math", {})
                return
            if tag in ("img", "image") and self.on_image:
                src = given.get("src") or given.get("xlink:href") or given.get("href")
                self._block(self.on_image(src, given.get("alt") or "") if src else None)
                return
            if tag == "table":
                if self.tables and self.tables[-1]:
                    self._end_cell()
                self.tables.append([])
                return
            if self.tables and tag in ("tr", "td", "th"):
                self._end_cell()
                rows = self.tables[-1]
                if tag == "tr":
                    rows.append([])
                    return
                if not rows:
                    rows.append([])
                rows[-1].append("")
                span = given.get("colspan") or ""
                self.span = min(int(span), 20) - 1 if span.isdecimal() and int(span) > 1 else 0
                return
        if tag in ("script", "style", "head", "nav"):
            self.skip += 1
        if tag in ("h1", "h2", "h3"):
            self._in_heading = True
            self._heading_buf = []
            self._add("\n\n## ")
        elif tag in self.BLOCK:
            self._add("\n\n")

    def handle_endtag(self, tag):
        if self.math is not None:
            self.math.end(tag.split(":")[-1])
            self.math_depth -= 1
            if self.math_depth <= 0:
                self._end_math()
            return
        if tag == "table" and self.tables and not self.skip:
            self._end_table()
            return
        if tag in ("script", "style", "head", "nav") and self.skip:
            self.skip -= 1
        if tag in ("h1", "h2", "h3") and self._in_heading:
            self._in_heading = False
            self.headings.append(" ".join("".join(self._heading_buf).split()))
            self._add("\n\n")
        elif tag in self.BLOCK:
            self._add("\n\n")

    def _end_math(self) -> None:
        try:
            latex = mathtext.from_mathml(self.math.close())
        except Exception:  # noqa: BLE001 - badly nested MathML
            latex = ""
        self.math = None
        if self.math_block and not self.tables:
            self._block(blocks.equation(latex))
        else:
            self._add(mathtext.readable(latex))

    def handle_data(self, data):
        if self.math is not None:
            self.math.data(data)
            return
        if self.skip:
            return
        if self._in_heading:
            self._heading_buf.append(data)
            self._add(" ".join(data.split()))
        else:
            self._add(re.sub(r"\s+", " ", data))

    def text(self) -> str:
        while self.tables:  # a table the file never closed
            self._end_table()
        raw = "".join(self.parts)
        raw = re.sub(r"[ \t]+\n", "\n", raw)
        return re.sub(r"\n{3,}", "\n\n", raw).strip()


def html_to_text(html: str, on_image=None) -> tuple[str, list[str]]:
    parser = _HTMLText(on_image)
    parser.feed(html)
    return parser.text(), parser.headings


class _PdfTables:
    """Opens the PDF a second time, with pdfplumber, only when a page really has ruled lines on it."""

    def __init__(self, data):
        self._data, self._pdf, self._used = data, None, 0

    def read(self, index: int) -> str | None:
        if self._used >= pdf_layout.MAX_TABLE_PAGES:
            return None
        self._used += 1
        try:
            if self._pdf is None:
                import pdfplumber

                self._pdf = pdfplumber.open(_binary(self._data))
            page = self._pdf.pages[index]
            try:
                return pdf_layout.text_with_tables(page)
            finally:
                page.close()  # frees the page's objects, so a long book does not pile up in memory
        except Exception:  # noqa: BLE001 - the page keeps its plain text
            return None

    def close(self) -> None:
        if self._pdf is not None:
            self._pdf.close()


def _read_pdf(data, sink: AssetSink | None) -> ExtractedDocument:
    from pypdf import PdfReader

    try:
        reader = PdfReader(_binary(data))
        if reader.is_encrypted:
            reader.decrypt("")
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"Could not open PDF: {exc}") from exc

    meta = reader.metadata or {}
    pages = []
    chars = 0
    truncated = False
    tables = _PdfTables(data)
    for page in reader.pages:
        if chars > MAX_TEXT_CHARS:
            truncated = True
            break
        scan = pdf_layout.PageScan()
        try:
            text = page.extract_text(visitor_text=scan.on_text, visitor_operand_before=scan.on_operator) or ""
        except Exception:  # noqa: BLE001
            text = ""
        if scan.rules >= pdf_layout.MIN_RULES and text.strip():
            text = tables.read(len(pages)) or text
        if sink:
            text = pdf_layout.add_images(page, text, scan, sink)
        pages.append(text)
        chars += len(text)
    tables.close()
    full = "\n\n".join(pages)
    ocr_used, ocr_note = False, ""
    if len(blocks.prose(full).split()) < 20:
        from . import ocr  # local import: optional dependency tree

        recognized = ocr.recognize(data)
        read = [p or "" for p in recognized or []]
        if len("\n\n".join(read).split()) >= 20:
            total, unread = len(reader.pages), sum(p is None for p in recognized)
            pages, ocr_used = read, True
            if total > len(read):
                ocr_note = f"Only the first {len(read)} of {total} scanned pages were read. "
            if unread:
                ocr_note += f"{unread} page{'s' if unread != 1 else ''} could not be read. "
            full = "\n\n".join(pages)
        else:
            raise ExtractionError(ocr.missing_reason() if not ocr.available() else "OCR could not find readable text in this PDF.")

    doc = ExtractedDocument(
        title=(meta.get("/Title") or "").strip() or None,
        author=(meta.get("/Author") or "").strip() or None,
        truncated=truncated,
        ocr=ocr_used,
        ocr_note=ocr_note,
    )
    # Prefer the PDF outline (bookmarks) for chapters when present.
    try:
        outline = [o for o in reader.outline if not isinstance(o, list)]
        marks = []
        for item in outline:
            page_no = reader.get_destination_page_number(item)
            marks.append((page_no, str(item.title).strip()))
        marks = sorted({m for m in marks if m[1]}, key=lambda m: m[0])
    except Exception:  # noqa: BLE001
        marks = []
    if len(marks) >= 2:
        for i, (start, title) in enumerate(marks):
            end = marks[i + 1][0] if i + 1 < len(marks) else len(pages)
            body = normalize_paragraphs("\n\n".join(pages[start:max(end, start + 1)]))
            if body.strip():
                doc.chapters.append(ExtractedChapter(title, body))
        if doc.chapters:
            if marks[0][0] > 0:
                front = normalize_paragraphs("\n\n".join(pages[: marks[0][0]]))
                if len(front.split()) > 60:
                    doc.chapters.insert(0, ExtractedChapter("Front matter", front))
            _map_pages(doc.chapters, pages)
            return doc
    doc.chapters = split_into_chapters(full)
    _map_pages(doc.chapters, pages)
    return doc


def _map_pages(chapters, pages: list[str]) -> None:
    from . import provenance  # local import: provenance depends on the ORM models, which depend on nothing here

    try:
        provenance.assign_pages(chapters, pages)
    except Exception:  # noqa: BLE001 - page mapping is an enhancement and must never fail an import
        pass


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _row_lines(rows: list[list[str]]) -> list[str]:
    """What is too small to be a table (one row or one column) as lines of text."""
    return [line for r in rows if (line := " | ".join(c.strip() for c in r if c.strip()))]


def _docx_text(paragraph) -> str:
    """The words of a Word paragraph, with equations inside a sentence as readable text (python-docx leaves them out)."""
    if paragraph._p.find(f".//{_M}oMath") is None:  # noqa: SLF001
        return paragraph.text.strip()
    out = []
    for el in paragraph._p:  # noqa: SLF001
        if el.tag == f"{_M}oMath":
            out.append(mathtext.readable(mathtext.from_omml(el)))
        elif el.tag != f"{_M}oMathPara":
            out.append("".join(t.text or "" for t in el.iter(f"{_W}t")))
    return "".join(out).strip()


def _docx_blocks(paragraph, part, sink: AssetSink | None) -> list[str]:
    """Displayed equations and pictures of a Word paragraph."""
    out = [blocks.equation(mathtext.from_omml(m)) for para in paragraph._p.iter(f"{_M}oMathPara") for m in para.iter(f"{_M}oMath")]  # noqa: SLF001
    for blip in paragraph._p.iter(f"{_A_NS}blip") if sink else ():  # noqa: SLF001
        picture = part.related_parts.get(blip.get(f"{_R}embed"))
        if picture is not None:
            out.append(sink.add(picture.blob))
    return [b for b in out if b]


def _read_docx(data, sink: AssetSink | None) -> ExtractedDocument:
    import docx
    from docx.table import Table

    try:
        d = docx.Document(_binary(data))
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"Could not open DOCX: {exc}") from exc
    props = d.core_properties
    lines: list[str] = []
    for para in d.iter_inner_content():  # paragraphs and tables in the order they are printed
        if isinstance(para, Table):
            rows = []
            for row in para.rows:
                cells, last = [], None
                for c in row.cells:  # a merged cell is listed once for every column it covers
                    cells.append("" if c._tc is last else " ".join(_docx_text(p) for p in c.paragraphs))  # noqa: SLF001
                    last = c._tc  # noqa: SLF001
                rows.append(cells)
            block = blocks.table(rows)
            lines.extend([block] if block else _row_lines(rows))
            lines.extend(b for row in para.rows for c in dict.fromkeys(row.cells) for p in c.paragraphs for b in _docx_blocks(p, d.part, sink))
            continue
        text = _docx_text(para)
        extra = _docx_blocks(para, d.part, sink)
        if not text:
            lines.extend(extra)
            continue
        style = (para.style.name or "").lower() if para.style is not None else ""
        if style.startswith("heading") or style == "title":
            level = re.findall(r"\d", style)
            if style == "title" or (level and int(level[0]) <= 2):
                lines.append(f"## {text}")
                lines.extend(extra)
                continue
        lines.append(text)
        lines.extend(extra)
    return ExtractedDocument(
        title=(props.title or "").strip() or None,
        author=clean_author(props.author),
        chapters=split_into_chapters("\n\n".join(lines)),
    )


# Generator names that libraries stamp into the author field; they are not a real author.
_PLACEHOLDER_AUTHORS = {"python-docx", "python docx", "python-pptx", "openpyxl", "unknown", "administrator", "user", "microsoft office user"}


def clean_author(value: str | None) -> str | None:
    name = (value or "").strip()
    return None if not name or name.lower() in _PLACEHOLDER_AUTHORS else name


_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"


def _slide_paragraphs(root) -> list[str]:
    """Visible text of one slide/notes part, one entry per text paragraph."""
    out = []
    for para in root.iter(f"{_A_NS}p"):
        text = "".join(t.text or "" for t in para.iter(f"{_A_NS}t")).strip()
        if text:
            out.append(text)
    return out


def _read_pptx(data, sink: AssetSink | None) -> ExtractedDocument:
    """Slides become sections (title + body + speaker notes), in presentation order."""
    try:
        zf = zipfile.ZipFile(_binary(data))
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"Could not open PPTX: {exc}") from exc
    with zf:
        names = set(zf.namelist())
        slides = sorted(
            (n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
            key=lambda n: int(re.findall(r"\d+", n)[-1]),
        )
        if not slides:
            raise ExtractionError("No slides found in this PPTX")
        sections: list[str] = []
        for number, name in enumerate(slides, start=1):
            try:
                root = ElementTree.fromstring(zf.read(name))
            except ElementTree.ParseError:
                continue
            title = ""
            body: list[str] = []
            for shape in root.iter(f"{_P_NS}sp"):
                ph = shape.find(f".//{_P_NS}ph")
                lines = _slide_paragraphs(shape)
                if not lines:
                    continue
                if ph is not None and ph.get("type") in ("title", "ctrTitle") and not title:
                    title = " ".join(lines)
                else:
                    body.extend(lines)
            for table in root.iter(f"{_A_NS}tbl"):  # tables: one row per line
                rows = [[" ".join(_slide_paragraphs(c)) for c in row.iter(f"{_A_NS}tc")] for row in table.iter(f"{_A_NS}tr")]
                block = blocks.table(rows)
                body.extend([block] if block else _row_lines(rows))
            notes: list[str] = []
            rels = f"ppt/slides/_rels/{posixpath.basename(name)}.rels"
            if sink and rels in names:
                targets = {r.get("Id"): r.get("Target", "") for r in ElementTree.fromstring(zf.read(rels))}
                for blip in root.iter(f"{_A_NS}blip"):
                    target = posixpath.normpath(posixpath.join("ppt/slides", targets.get(blip.get(f"{_R}embed"), "")))
                    if target in names and zf.getinfo(target).file_size <= MAX_SOURCE_BYTES:
                        block = sink.add(zf.read(target))
                        if block:
                            body.append(block)
            if rels in names:
                match = re.search(r'Target="[^"]*(notesSlides/[^"]+\.xml)"', zf.read(rels).decode("utf-8", errors="ignore"))
                note_part = f"ppt/{match.group(1)}" if match else ""
                if note_part in names:
                    try:
                        notes = _slide_paragraphs(ElementTree.fromstring(zf.read(note_part)))
                    except ElementTree.ParseError:
                        notes = []
                    notes = [n for n in notes if not n.isdigit()]  # drop the slide-number placeholder
            parts = [f"## {title or f'Slide {number}'}"] + body
            if notes:
                parts.append("Speaker notes: " + " ".join(notes))
            sections.append("\n\n".join(parts))
    return ExtractedDocument(chapters=split_into_chapters("\n\n".join(sections)))


def _odt_lines(root, zf, sink: AssetSink | None) -> list[str]:
    text_ns = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
    table_ns = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
    lines: list[str] = []

    def visit(el) -> None:
        if el.tag == f"{table_ns}table":
            rows = [[" ".join("".join(c.itertext()).split()) for c in row if c.tag in (f"{table_ns}table-cell", f"{table_ns}covered-table-cell")]
                    for row in el.iter(f"{table_ns}table-row")]
            block = blocks.table(rows)
            lines.extend([block] if block else _row_lines(rows))
            return
        if el.tag in (f"{text_ns}h", f"{text_ns}p"):
            text = "".join(el.itertext()).strip()
            if text:
                lines.append(f"## {text}" if el.tag == f"{text_ns}h" else text)
            for image in el.iter("{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}image") if sink else ():
                target = image.get("{http://www.w3.org/1999/xlink}href", "").removeprefix("./")
                if target in zf.namelist() and zf.getinfo(target).file_size <= MAX_SOURCE_BYTES:
                    block = sink.add(zf.read(target))
                    if block:
                        lines.append(block)
            return
        for child in el:
            visit(child)

    visit(root)
    return lines


def _read_odt(data, sink: AssetSink | None) -> ExtractedDocument:
    try:
        with zipfile.ZipFile(_binary(data)) as zf:
            root = ElementTree.fromstring(zf.read("content.xml"))
            lines = _odt_lines(root, zf, sink)
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"Could not open ODT: {exc}") from exc
    return ExtractedDocument(chapters=split_into_chapters("\n\n".join(lines)))


def _read_epub(data, sink: AssetSink | None) -> ExtractedDocument:
    try:
        zf = zipfile.ZipFile(_binary(data))
        container = ElementTree.fromstring(zf.read("META-INF/container.xml"))
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"Could not open EPUB: {exc}") from exc
    ns = {"c": "urn:oasis:names:tc:opendocument:xmlns:container"}
    rootfile = container.find(".//c:rootfile", ns)
    if rootfile is None:
        raise ExtractionError("EPUB is missing its package file")
    opf_path = rootfile.attrib["full-path"]
    opf = ElementTree.fromstring(zf.read(opf_path))
    opf_dir = posixpath.dirname(opf_path)
    opf_ns = {"opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/"}
    title_el = opf.find(".//dc:title", opf_ns)
    author_el = opf.find(".//dc:creator", opf_ns)
    manifest = {
        item.attrib["id"]: item.attrib["href"]
        for item in opf.findall(".//opf:manifest/opf:item", opf_ns)
        if "href" in item.attrib
    }
    spine = [i.attrib["idref"] for i in opf.findall(".//opf:spine/opf:itemref", opf_ns)]

    doc = ExtractedDocument(
        title=title_el.text.strip() if title_el is not None and title_el.text else None,
        author=author_el.text.strip() if author_el is not None and author_el.text else None,
    )
    names = set(zf.namelist())
    held = ""  # pictures on a page of their own, waiting for the text that follows
    for idref in spine:
        href = manifest.get(idref)
        if not href:
            continue
        path = posixpath.normpath(posixpath.join(opf_dir, unquote(href.split("#")[0])))

        def picture(src: str, alt: str, folder=posixpath.dirname(path)) -> str | None:
            target = posixpath.normpath(posixpath.join(folder, unquote(src.split("#")[0])))
            if sink is None or target not in names or zf.getinfo(target).file_size > MAX_SOURCE_BYTES:
                return None
            return sink.add(zf.read(target), alt)

        cover = "cover" in f"{idref} {href}".lower()  # the cover is already shown as the book's cover
        try:
            html = zf.read(path).decode("utf-8", errors="ignore")
        except KeyError:
            continue
        text, headings = html_to_text(html, None if cover else picture)
        text = re.sub(r"^## .*$", "", text, flags=re.MULTILINE) if headings else text
        body = normalize_paragraphs(text)
        if len(blocks.prose(body).split()) < 30:
            if "](asset:" in body:
                held += body + "\n\n"
            continue
        body, held = held + body, ""
        title = headings[0] if headings else _auto_title(body.split("\n\n"), len(doc.chapters) + 1)
        doc.chapters.append(ExtractedChapter(title[:200], body))
    if not doc.chapters:
        raise ExtractionError("No readable text found in this EPUB")
    if held:
        doc.chapters[-1].content += "\n\n" + held.strip()
    doc.chapters = _split_oversized(doc.chapters)
    return doc


def _read_rtf(data: bytes) -> str:
    text = data.decode("latin-1", errors="ignore")
    text = re.sub(r"\\par[d]?", "\n\n", text)
    text = re.sub(r"\{\\\*[^{}]*\}", "", text)
    text = re.sub(r"\\'[0-9a-f]{2}", "", text)
    text = re.sub(r"\\[a-z]+-?\d* ?", "", text)
    return text.replace("{", "").replace("}", "")


def _read_xml(xml: str) -> str:
    """Readable text of an XML file. Tags are stripped with a regex rather than parsed, so entity-expansion tricks never run."""
    xml = re.sub(r"<!\[CDATA\[(.*?)\]\]>", lambda m: m.group(1), xml, flags=re.S)
    xml = re.sub(r"<!--.*?-->|<\?.*?\?>|<!DOCTYPE[^>]*>", " ", xml, flags=re.S)
    xml = re.sub(r"</(?:p|para|paragraph|title|heading|h\d|section|item|entry|row|li|div|br)\s*>|<br\s*/?>", "\n\n", xml, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", xml))
    return normalize_paragraphs(re.sub(r"[ \t]+", " ", text))


_MD_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
_TEX_DISPLAY = re.compile(r"\\\[(.+?)\\\]|\\begin\{(equation|align|gather|multline|displaymath)(\*?)\}(.+?)\\end\{\2\3\}|\$\$(.+?)\$\$", re.S)


def _tex_blocks(text: str) -> str:
    """Displayed equations of a LaTeX or Markdown file as equation blocks."""

    def show(m: re.Match) -> str:
        latex = re.sub(r"\\(?:label|tag)\{[^}]*\}|\\nonumber", "", m.group(1) or m.group(4) or m.group(5))
        if m.group(2) in ("align", "gather", "multline"):
            latex = rf"\begin{{aligned}}{latex}\end{{aligned}}"
        block = blocks.equation(latex)
        return f"\n\n{block}\n\n" if block else " "

    return _TEX_DISPLAY.sub(show, text)


def _md_tables(text: str) -> str:
    """Markdown tables, with or without outer pipes, as table blocks standing on their own."""
    out, lines, i = [], text.split("\n"), 0
    while i < len(lines):
        if i + 1 < len(lines) and "|" in lines[i] and _MD_RULE.match(lines[i + 1]):
            end = i + 2
            while end < len(lines) and "|" in lines[end] and lines[end].strip():
                end += 1
            rows = [[c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", re.sub(r"^\||(?<!\\)\|$", "", ln.strip()))] for k, ln in enumerate(lines[i:end]) if k != 1]
            out += ["", blocks.table(rows) or "\n".join(lines[i:end]), ""]
            i = end
        else:
            out.append(lines[i])
            i += 1
    return "\n".join(out)


def _embedded_picture(sink: AssetSink, src: str, alt: str) -> str | None:
    """A picture stored inside a web page itself. Linked ones are not fetched: the page may come from anyone."""
    m = re.match(r"data:image/[\w.+-]+;base64,", src)
    if not m or len(src) > MAX_SOURCE_BYTES:
        return None
    try:
        return sink.add(base64.b64decode(src[m.end():]), alt)
    except ValueError:
        return None


def extract(filename: str, data, sink: AssetSink | None = None) -> ExtractedDocument:
    """`data` is the file's bytes or a path to it on disk (preferred for large uploads). Pictures go to `sink`; without one they are left out."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "txt"
    if ext not in SUPPORTED_FORMATS:
        raise ExtractionError(f"Unsupported file type .{ext}")
    if ext == "pdf":
        doc = _read_pdf(data, sink)
    elif ext == "docx":
        doc = _read_docx(data, sink)
    elif ext == "epub":
        doc = _read_epub(data, sink)
    elif ext == "pptx":
        doc = _read_pptx(data, sink)
    elif ext == "odt":
        doc = _read_odt(data, sink)
    else:
        raw, truncated = _text_bytes(data)
        if ext in ("html", "htm"):
            text, _ = html_to_text(raw.decode("utf-8", errors="ignore"), sink and (lambda src, alt: _embedded_picture(sink, src, alt)))
        elif ext == "rtf":
            text = _read_rtf(raw)
        elif ext == "xml":
            text = _read_xml(raw.decode("utf-8", errors="ignore"))
        elif raw.startswith(b"\xff\xfe"):
            text = raw.decode("utf-16", errors="ignore")
        else:
            text = raw.decode("utf-8", errors="ignore")
        if ext in ("tex", "md", "markdown"):
            text = _tex_blocks(text)
        if ext in ("md", "markdown"):
            text = _md_tables(text)
        doc = ExtractedDocument(chapters=split_into_chapters(text), truncated=truncated)
    doc.chapters = [c for c in doc.chapters if c.content.strip()]
    if not doc.chapters:
        raise ExtractionError("No readable text was found in this document")
    return doc


def guess_doc_type(doc: ExtractedDocument, filename: str) -> str:
    titles = " ".join(c.title.lower() for c in doc.chapters)
    if any(k in titles for k in ("abstract", "methodology", "literature review", "references")) and doc.word_count < 30000:
        return "PAPER"
    if doc.word_count > 25000 or any("chapter" in c.title.lower() for c in doc.chapters):
        return "BOOK"
    return "DOCUMENT"
