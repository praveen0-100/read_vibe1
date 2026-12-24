"""Non-prose paragraphs inside chapter text: pictures, tables and equations.

Chapters stay plain text, so highlights, narration and paragraph numbers keep working. A special block is one paragraph:

    ![caption](asset:<id>#<w>x<h>)  a picture stored in `document_assets`
    | a | b |\n| --- | --- |\n...   a table (one row per line)
    $$ \\frac{a}{b} $$              an equation in LaTeX

`src/lib/blocks.js` parses the same three forms.
"""
from __future__ import annotations

import re

IMAGE_RE = re.compile(r"^!\[([^\]]*)\]\(asset:([0-9a-f]{32})(?:#(\d+)x(\d+))?\)$")
_EQUATION_RE = re.compile(r"^\$\$(.+)\$\$$", re.S)
_RULE_RE = re.compile(r"^\|(?:\s*:?-{3,}:?\s*\|)+$")


def kind(paragraph: str) -> str:
    """image | table | equation | text"""
    p = paragraph.strip()
    if p.startswith("![") and IMAGE_RE.match(p):
        return "image"
    if p.startswith("$$") and _EQUATION_RE.match(p):
        return "equation"
    lines = p.split("\n")
    if len(lines) >= 2 and lines[0].startswith("|") and _RULE_RE.match(lines[1].strip()):
        return "table"
    return "text"


def _cell(value: str) -> str:
    return " ".join(value.split()).replace("\\", "\\\\").replace("|", "\\|")


def table(rows: list[list[str]]) -> str | None:
    """Rows of cells -> a table block. None when it is not really a table (needs two rows and two columns of content)."""
    rows = [[_cell(c or "") for c in r] for r in rows]
    rows = [r for r in rows if any(r)]
    width = max((len(r) for r in rows), default=0)
    keep = [i for i in range(width) if any(i < len(r) and r[i] for r in rows)]
    if len(rows) < 2 or len(keep) < 2:
        return None
    rows = [[r[i] if i < len(r) else "" for i in keep] for r in rows]
    lines = ["| " + " | ".join(r) + " |" for r in rows]
    lines.insert(1, "|" + " --- |" * len(keep))
    return "\n".join(lines)


def table_rows(paragraph: str) -> list[list[str]]:
    out = []
    for i, line in enumerate(paragraph.strip().split("\n")):
        if i == 1:
            continue
        cells = re.split(r"(?<!\\)\|", line.strip().strip("|") if not line.strip().endswith("\\|") else line.strip()[1:])
        out.append([re.sub(r"\\([|\\])", r"\1", c.strip()) for c in cells])
    return out


def equation(latex: str) -> str | None:
    latex = " ".join(latex.replace("$$", "").split())
    return f"$$ {latex} $$" if latex else None


def image(asset_id: str, caption: str = "", size: tuple[int, int] | None = None) -> str:
    caption = " ".join(re.sub(r"[\[\]]", " ", caption).split())[:300]
    return f"![{caption}](asset:{asset_id}{f'#{size[0]}x{size[1]}' if size else ''})"


def plain(paragraph: str) -> str:
    """The words of a block, for search and AI context: a caption, the cells, or the LaTeX."""
    k = kind(paragraph)
    if k == "image":
        return IMAGE_RE.match(paragraph.strip()).group(1)
    if k == "table":
        return ". ".join(", ".join(c for c in r if c) for r in table_rows(paragraph))
    return paragraph


def spoken(paragraph: str) -> str:
    """What narration says for a block. Tables and equations read aloud cell by cell are noise, so they are announced."""
    k = kind(paragraph)
    if k == "image":
        caption = IMAGE_RE.match(paragraph.strip()).group(1)
        return f"Picture: {caption}." if caption else ""
    if k == "table":
        head = [c for c in table_rows(paragraph)[0] if c]
        return f"A table is shown here, with columns {', '.join(head)}." if head else "A table is shown here."
    if k == "equation":
        return "An equation is shown here."
    return paragraph


def _has_blocks(text: str) -> bool:
    return "](asset:" in text or "$$" in text or "|--" in text or "| --- |" in text


def _each(text: str, convert) -> str:
    if not _has_blocks(text):
        return text
    return "\n\n".join(q for p in re.split(r"\n\s*\n", text) if p.strip() and (q := p if kind(p) == "text" else convert(p)))


def narration(text: str) -> str:
    return _each(text, spoken)


def markdown(text: str) -> str:
    """For an exported file: tables and equations are Markdown already, a picture becomes its caption."""
    return _each(text, lambda p: f"*[Picture{': ' + plain(p) if plain(p) else ''}]*" if kind(p) == "image" else p)


def flat(text: str) -> str:
    """Chapter text with every block as one plain paragraph, so paragraph numbers stay the same. For search, AI context and counting."""
    return _each(text, lambda p: plain(p) or "Picture.")


def prose(text: str) -> str:
    """Chapter text without pictures, tables and equations: what sentence-based features (summaries, quizzes) should read."""
    return _each(text, lambda p: "")
