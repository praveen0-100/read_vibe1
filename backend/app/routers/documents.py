"""Library, reading content, progress, highlights and bookmarks."""
import re
from typing import Literal

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, Response
from starlette.concurrency import run_in_threadpool
from sqlalchemy import func, or_, select

from ..config import get_settings
from ..deps import DB, CurrentUser, created_before, get_owned, get_owned_document, made_at, newer_than, stamp
from ..models import Audiobook, Bookmark, Chapter, CollectionItem, Document, DocumentAsset, ExtractionReport, Highlight, ShareLink, Sketch, aware, utcnow
from ..schemas import (
    BookmarkCreate,
    CastIn,
    DocumentCreateText,
    DocumentUpdate,
    HighlightCreate,
    HighlightUpdate,
    ProgressUpdate,
    ReportIn,
    SketchCreate,
)
from ..serializers import bookmark_out, chapter_rows, document_out, highlight_out, iso, sketch_out
from ..services import cast, covers, provenance, render, extraction, ingest, recommend, storage

router = APIRouter(prefix="/documents", tags=["documents"])


def _audio_doc_ids(db, user_id: str) -> set[str]:
    return set(db.scalars(select(Audiobook.document_id).where(Audiobook.owner_id == user_id, Audiobook.status == "ready")))


@router.get("")
def list_documents(
    user: CurrentUser,
    db: DB,
    q: str | None = None,
    type: Literal["BOOK", "PAPER", "DOCUMENT"] | None = None,
    favorites: bool = False,
    offline: bool = False,
    tag: str | None = None,
    sort: Literal["recent", "title", "progress", "added", "type"] = "recent",
):
    stmt = select(Document).where(Document.owner_id == user.id)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(func.lower(Document.title).like(like), func.lower(Document.author).like(like), func.lower(Document.description).like(like)))
    if type:
        stmt = stmt.where(Document.doc_type == type)
    if favorites:
        stmt = stmt.where(Document.favorite.is_(True))
    if offline:
        stmt = stmt.where(Document.offline.is_(True))
    docs = db.scalars(stmt).all()
    if tag:
        docs = [d for d in docs if tag.lower() in [t.lower() for t in d.tags or []]]
    keyfuncs = {
        "recent": lambda d: (d.pinned, (d.last_opened_at or d.created_at).timestamp()),
        "title": lambda d: d.title.lower(),
        "progress": lambda d: d.progress,
        "added": lambda d: d.created_at.timestamp(),
        "type": lambda d: (d.doc_type, d.title.lower()),
    }
    docs = sorted(docs, key=keyfuncs[sort], reverse=sort in ("recent", "progress", "added"))
    audio = _audio_doc_ids(db, user.id)
    rows = chapter_rows(db, [d.id for d in docs])  # one light query instead of every book's full text
    return [document_out(d, with_chapters=False, audio_ready=d.id in audio, rows=rows[d.id]) for d in docs]


@router.get("/recommendations")
def recommendations(user: CurrentUser, db: DB):
    """Library categories, ranked interests (with a Gutenberg topic each) and related unfinished books, with the reason for each."""
    return recommend.build(list(db.scalars(select(Document).where(Document.owner_id == user.id))))


@router.get("/tags")
def list_tags(user: CurrentUser, db: DB):
    counts: dict[str, int] = {}
    for tags in db.scalars(select(Document.tags).where(Document.owner_id == user.id)):
        for t in tags or []:
            counts[t] = counts.get(t, 0) + 1
    return [{"tag": t, "count": c} for t, c in sorted(counts.items(), key=lambda kv: -kv[1])]


@router.post("/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_document(request: Request, user: CurrentUser, db: DB, file: UploadFile = File(...)):
    settings = get_settings()
    filename = file.filename or "document.txt"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in extraction.SUPPORTED_FORMATS:
        raise HTTPException(status_code=415, detail=f"Unsupported file type. Supported: {', '.join(sorted(extraction.SUPPORTED_FORMATS))}")
    limit = settings.max_upload_mb * 1024 * 1024
    human = f"{settings.max_upload_mb / 1024:g} GB" if settings.max_upload_mb >= 1024 else f"{settings.max_upload_mb} MB"
    # Reject early when the client declares an oversized body (the streaming check below is authoritative).
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit + 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"Files must be {human} or smaller")
    try:
        doc, job_id = await ingest.create_from_stream(db, user.id, filename, file, limit)
    except storage.TooLarge as exc:
        raise HTTPException(status_code=413, detail=f"Files must be {human} or smaller") from exc
    except extraction.ExtractionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"document": document_out(doc, with_chapters=False), "job_id": job_id}


@router.post("/text", status_code=status.HTTP_201_CREATED)
def create_text_document(body: DocumentCreateText, user: CurrentUser, db: DB):
    try:
        doc = ingest.create_from_text(db, user.id, body.title, body.author, body.content, body.doc_type, body.tags)
    except extraction.ExtractionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return document_out(doc)


@router.get("/{document_id}")
def get_document(document_id: str, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    return document_out(doc, audio_ready=doc.id in _audio_doc_ids(db, user.id), rows=chapter_rows(db, [doc.id])[doc.id])


@router.patch("/{document_id}")
def update_document(document_id: str, body: DocumentUpdate, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(doc, field, value)
    db.commit()
    return document_out(doc, rows=chapter_rows(db, [doc.id])[doc.id])


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: str, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    storage.delete(doc.file_path)
    storage.delete(doc.cover_path)
    # rows that point at the document go with it (SQLite does not enforce ON DELETE CASCADE by default)
    db.query(CollectionItem).filter(CollectionItem.document_id == doc.id).delete()
    db.query(ShareLink).filter(ShareLink.document_id == doc.id).delete()
    db.delete(doc)
    db.commit()


@router.post("/{document_id}/open")
def mark_opened(document_id: str, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    doc.last_opened_at = utcnow()
    db.commit()
    return {"ok": True}


@router.get("/{document_id}/chapters/{index}")
def get_chapter(document_id: str, index: int, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    if doc.status != "ready":
        raise HTTPException(status_code=409, detail=f"Document is {doc.status}")
    ch = db.scalar(select(Chapter).where(Chapter.document_id == doc.id, Chapter.position == index))
    if not ch:
        raise HTTPException(status_code=404, detail="Chapter not found")
    return {"index": ch.position, "title": ch.title, "content": ch.content, "word_count": ch.word_count,
            "total": db.scalar(select(func.count()).select_from(Chapter).where(Chapter.document_id == doc.id)),
            "page_start": ch.page_start, "page_end": ch.page_end, "paragraph_pages": ch.paragraph_pages}


@router.get("/{document_id}/package")
def offline_package(document_id: str, user: CurrentUser, db: DB):
    """Everything needed to read the document offline in one response."""
    doc = get_owned_document(db, user, document_id)
    return {
        "document": document_out(doc),
        "chapters": [{"index": c.position, "title": c.title, "content": c.content} for c in doc.chapters],
        "highlights": [highlight_out(h) for h in db.scalars(select(Highlight).where(Highlight.document_id == doc.id))],
        "bookmarks": [bookmark_out(b) for b in db.scalars(select(Bookmark).where(Bookmark.document_id == doc.id))],
        "assets": [{"id": a.id, "width": a.width, "height": a.height} for a in db.execute(select(DocumentAsset.id, DocumentAsset.width, DocumentAsset.height).where(DocumentAsset.document_id == doc.id))],
    }


@router.get("/{document_id}/assets/{asset_id}")
def get_asset(document_id: str, asset_id: str, user: CurrentUser, db: DB):
    """One picture of a book. main.py locks SVGs down, because one opened as a page could otherwise run scripts."""
    owned = select(DocumentAsset).join(Document, Document.id == DocumentAsset.document_id)
    a = db.scalar(owned.where(DocumentAsset.id == asset_id, DocumentAsset.document_id == document_id, Document.owner_id == user.id))
    if a is None:
        raise HTTPException(status_code=404, detail="This picture is not available")
    return Response(a.data, media_type=a.media_type, headers={"Cache-Control": "private, max-age=2592000, immutable"})


@router.get("/{document_id}/outline")
def outline(document_id: str, user: CurrentUser, db: DB):
    """Chapter tree with character offsets into the concatenated text, so a position can be stored as an offset."""
    doc = get_owned_document(db, user, document_id)
    offset, items = 0, []
    # lengths are measured by the database, so the chapter text never crosses the wire
    stmt = (select(Chapter.position, Chapter.title, Chapter.page_start, func.length(Chapter.content).label("chars"))
            .where(Chapter.document_id == doc.id).order_by(Chapter.position))
    for c in db.execute(stmt):
        chars = c.chars or 0
        items.append({"index": c.position, "title": c.title, "level": 1, "start_offset": offset, "chars": chars, "page_start": c.page_start})
        offset += chars
    return {"items": items, "total_chars": offset}


@router.post("/{document_id}/reports", status_code=201)
def report_extraction_error(document_id: str, body: ReportIn, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    r = ExtractionReport(owner_id=user.id, document_id=doc.id, chapter_index=body.chapter_index, text=body.text, kind=body.kind, comment=body.comment)
    db.add(r)
    db.commit()
    return {"id": r.id, "kind": r.kind, "created_at": iso(r.created_at)}


@router.get("/{document_id}/render")
def render_original(document_id: str, user: CurrentUser, db: DB):
    """The uploaded file shown as written (DOCX / text / Markdown). PDFs are displayed by the browser from /file."""
    doc = get_owned_document(db, user, document_id)
    if not doc.file_path or not render.can_render(doc.file_format):
        raise HTTPException(status_code=404, detail="There is no original view for this kind of document")
    try:
        path = storage.fetch(doc.file_path)
    except storage.Missing:
        raise HTTPException(status_code=404, detail="The original file is no longer on the server. The text is still here to read.") from None
    return render.render(path, doc.file_format)


@router.get("/{document_id}/locate")
def locate(document_id: str, user: CurrentUser, db: DB, chapter: int = Query(ge=0), paragraph: int = Query(ge=0)):
    """SourceLocator for one paragraph: chapter, paragraph and (for PDFs) the original page."""
    doc = get_owned_document(db, user, document_id)
    return provenance.locator(doc, chapter, paragraph)


@router.get("/{document_id}/file")
def download_file(document_id: str, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    if not doc.file_path:
        raise HTTPException(status_code=404, detail="No original file for this document")
    try:
        path = storage.fetch(doc.file_path)
    except storage.Missing:
        raise HTTPException(status_code=404, detail="The original file is no longer on the server. The text is still here to read.") from None
    return FileResponse(path, filename=f"{storage.safe_name(doc.title)}.{doc.file_format.lower()}")


@router.get("/{document_id}/cover")
def get_cover(document_id: str, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    try:
        path = storage.fetch(doc.cover_path) if doc.cover_path else None
    except storage.Missing:
        path = None
    if not path:
        raise HTTPException(status_code=404, detail="This document has no cover image")
    media = covers.MEDIA_TYPES.get(path.suffix.lstrip(".").lower(), "application/octet-stream")
    return FileResponse(path, media_type=media, headers={"Cache-Control": "private, max-age=3600"})


@router.put("/{document_id}/cover")
async def set_cover(document_id: str, user: CurrentUser, db: DB, file: UploadFile = File(...)):
    """Custom artwork (highest priority in the cover hierarchy). The bytes are sniffed, not trusted by name."""
    doc = get_owned_document(db, user, document_id)
    data = await file.read(covers.MAX_COVER_BYTES + 1)
    try:
        new_path = await run_in_threadpool(covers.save_cover, user.id, doc.id, data)
    except ValueError as exc:
        raise HTTPException(status_code=415 if "must be a" in str(exc) else 413, detail=str(exc)) from exc
    if doc.cover_path and doc.cover_path != new_path:
        storage.delete(doc.cover_path)
    doc.cover_path = new_path
    db.commit()
    return document_out(doc, with_chapters=False, rows=chapter_rows(db, [doc.id])[doc.id])


@router.delete("/{document_id}/cover", status_code=204)
def delete_cover(document_id: str, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    storage.delete(doc.cover_path)
    doc.cover_path = None
    db.commit()


@router.put("/{document_id}/progress")
def update_progress(document_id: str, body: ProgressUpdate, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    made = made_at(body.age)
    if made and doc.progress_at and aware(doc.progress_at) > made:  # read further on another device since then
        return {"progress": doc.progress, "current_chapter": doc.current_chapter}
    total_words = doc.word_count or 1
    before = sum(c.word_count for c in doc.chapters[: body.chapter_index])
    current = doc.chapters[body.chapter_index].word_count if body.chapter_index < len(doc.chapters) else 0
    progress = min(100.0, 100.0 * (before + current * body.scroll_ratio) / total_words)
    doc.current_chapter = min(body.chapter_index, max(0, len(doc.chapters) - 1))
    doc.scroll_ratio = body.scroll_ratio
    doc.progress = round(progress, 2)
    doc.progress_at = made or utcnow()
    doc.last_opened_at = max(doc.progress_at, aware(doc.last_opened_at)) if doc.last_opened_at else doc.progress_at
    if body.mode:
        doc.last_mode = body.mode
    db.commit()
    return {"progress": doc.progress, "current_chapter": doc.current_chapter}


@router.get("/{document_id}/search")
def search_in_document(document_id: str, user: CurrentUser, db: DB, q: str = Query(min_length=1, max_length=200)):
    doc = get_owned_document(db, user, document_id)
    pattern = re.compile(re.escape(q), re.IGNORECASE)
    matches = []
    for ch in doc.chapters:
        title_hit = bool(pattern.search(ch.title))
        text = ch.flat
        for m in pattern.finditer(text):
            start, end = max(0, m.start() - 70), min(len(text), m.end() + 70)
            matches.append({
                "chapter_index": ch.position,
                "chapter_title": ch.title,
                "offset": m.start(),
                "before": ("…" if start else "") + text[start : m.start()].replace("\n", " "),
                "match": m.group(0),
                "after": text[m.end() : end].replace("\n", " ") + ("…" if end < len(text) else ""),
            })
            if len(matches) >= 300:
                break
        if title_hit and not any(x["chapter_index"] == ch.position for x in matches):
            matches.append({"chapter_index": ch.position, "chapter_title": ch.title, "offset": 0, "before": "", "match": ch.title, "after": " (chapter title)"})
    return {"query": q, "total": len(matches), "matches": matches}


# ─── Highlights ───────────────────────────────────────────────────────────────
@router.get("/{document_id}/highlights")
def list_highlights(document_id: str, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    rows = db.scalars(select(Highlight).where(Highlight.document_id == doc.id).order_by(Highlight.chapter_index, Highlight.created_at))
    return [highlight_out(h) for h in rows]


@router.post("/{document_id}/highlights", status_code=201)
def create_highlight(document_id: str, body: HighlightCreate, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    if (h := created_before(db, Highlight, user, body.id)) is not None:
        return highlight_out(h)
    h = Highlight(owner_id=user.id, document_id=doc.id, **body.model_dump(exclude={"marks", "age", "id"}),
                  marks=body.marks.model_dump(exclude_none=True) if body.marks else {}, **stamp(body))
    db.add(h)
    db.commit()
    return highlight_out(h)


@router.patch("/highlights/{highlight_id}")
def update_highlight(highlight_id: str, body: HighlightUpdate, user: CurrentUser, db: DB):
    h = get_owned(db, Highlight, user, highlight_id, "Highlight")
    made = made_at(body.age)
    if newer_than(h, made):
        return highlight_out(h)
    if made:
        h.updated_at = made
    for k, v in body.model_dump(exclude_unset=True, exclude={"age"}).items():
        if k == "marks":
            v = {m: c for m, c in (v or {}).items() if c}  # a null colour removes that style
        setattr(h, k, v)
    db.commit()
    return highlight_out(h)


@router.delete("/highlights/{highlight_id}", status_code=204)
def delete_highlight(highlight_id: str, user: CurrentUser, db: DB):
    h = get_owned(db, Highlight, user, highlight_id, "Highlight")
    db.delete(h)
    db.commit()


# ─── Sketches (stylus / pen strokes over a page) ──────────────────────────────
@router.get("/{document_id}/sketches")
def list_sketches(document_id: str, user: CurrentUser, db: DB, chapter: int | None = None):
    doc = get_owned_document(db, user, document_id)
    q = select(Sketch).where(Sketch.document_id == doc.id, Sketch.owner_id == user.id)
    if chapter is not None:
        q = q.where(Sketch.chapter_index == chapter)
    return [sketch_out(s) for s in db.scalars(q.order_by(Sketch.created_at))]


@router.post("/{document_id}/sketches", status_code=201)
def create_sketch(document_id: str, body: SketchCreate, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    s = Sketch(owner_id=user.id, document_id=doc.id, **body.model_dump())
    db.add(s)
    db.commit()
    return sketch_out(s)


@router.delete("/{document_id}/sketches", status_code=204)
def clear_sketches(document_id: str, user: CurrentUser, db: DB, chapter: int | None = None):
    doc = get_owned_document(db, user, document_id)
    q = select(Sketch).where(Sketch.document_id == doc.id, Sketch.owner_id == user.id)
    if chapter is not None:
        q = q.where(Sketch.chapter_index == chapter)
    for s in db.scalars(q):
        db.delete(s)
    db.commit()


@router.delete("/sketches/{sketch_id}", status_code=204)
def delete_sketch(sketch_id: str, user: CurrentUser, db: DB):
    s = get_owned(db, Sketch, user, sketch_id, "Sketch")
    db.delete(s)
    db.commit()


# ─── Bookmarks ────────────────────────────────────────────────────────────────
@router.get("/{document_id}/bookmarks")
def list_bookmarks(document_id: str, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    rows = db.scalars(select(Bookmark).where(Bookmark.document_id == doc.id).order_by(Bookmark.chapter_index, Bookmark.scroll_ratio))
    return [bookmark_out(b) for b in rows]


@router.post("/{document_id}/bookmarks", status_code=201)
def create_bookmark(document_id: str, body: BookmarkCreate, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, document_id)
    if (b := created_before(db, Bookmark, user, body.id)) is not None:
        return bookmark_out(b)
    b = Bookmark(owner_id=user.id, document_id=doc.id, **body.model_dump(exclude={"age", "id"}), **stamp(body))
    db.add(b)
    db.commit()
    return bookmark_out(b)


@router.delete("/bookmarks/{bookmark_id}", status_code=204)
def delete_bookmark(bookmark_id: str, user: CurrentUser, db: DB):
    b = get_owned(db, Bookmark, user, bookmark_id, "Bookmark")
    db.delete(b)
    db.commit()


@router.post("/{doc_id}/cast")
def cast_hints(doc_id: str, body: CastIn, user: CurrentUser, db: DB):
    """Which of these characters are men and which are women, from the whole document's own words (None = unclear)."""
    doc = get_owned_document(db, user, doc_id)
    text = "\n".join(c.prose for c in doc.chapters)[:1_500_000]
    return {"hints": cast.hints(text, body.names)}
