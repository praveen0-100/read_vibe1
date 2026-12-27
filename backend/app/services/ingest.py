"""Document ingestion pipeline: store → extract → segment → index (runs as a background job)."""
from __future__ import annotations

import hashlib
import random

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import Chapter, Document, DocumentAsset
from . import assets, blocks, covers, extraction, jobs, library_search, nlp, storage

COLORS = ["coral", "blue", "lavender", "amber", "green", "rose"]


def _title_from_filename(filename: str) -> str:
    stem = filename.rsplit(".", 1)[0]
    return " ".join(stem.replace("_", " ").replace("-", " ").split()).title()[:300] or "Untitled document"


def write_chapters(db: Session, doc: Document, chapters: list[extraction.ExtractedChapter]) -> None:
    doc.chapters.clear()
    doc.index_version = None  # the old passages describe the old text
    db.flush()
    for i, ch in enumerate(chapters):
        doc.chapters.append(Chapter(position=i, title=ch.title[:300], content=ch.content, word_count=ch.word_count,
                                    page_start=ch.page_start, page_end=ch.page_end, paragraph_pages=ch.paragraph_pages))
    doc.word_count = sum(c.word_count for c in chapters)


def describe(chapters: list[extraction.ExtractedChapter]) -> tuple[str, list[str]]:
    text = "\n\n".join(blocks.prose(c.content) for c in chapters[:3])[:200_000]
    lead = nlp.top_sentences(text, 2)
    sample = "\n\n".join(blocks.prose(c.content)[:20_000] for c in chapters[:40])  # bounded work for huge files
    tags = [t for t in nlp.key_phrases(sample, 4) if len(t) < 24][:3]
    return " ".join(lead)[:600], tags


def _new_upload_doc(db: Session, owner_id: str, filename: str) -> Document:
    ext = filename.rsplit(".", 1)[-1].upper() if "." in filename else "TXT"
    doc = Document(
        owner_id=owner_id,
        title=_title_from_filename(filename),
        author="Processing…",
        file_format="MD" if ext == "MARKDOWN" else ext,
        status="processing",
        color=random.choice(COLORS),
    )
    db.add(doc)
    db.flush()
    return doc


def _queue(db: Session, owner_id: str, doc: Document, filename: str) -> str:
    config = {"document_id": doc.id, "filename": filename}
    job = jobs.create_job(db, owner_id, "document", f"Processing “{doc.title}”", ref_id=doc.id, config=config)
    jobs.submit(job.id, _runner(config))
    return job.id


def create_from_upload(db: Session, owner_id: str, filename: str, data: bytes) -> tuple[Document, str]:
    """In-memory variant (small files, imports, tests)."""
    doc = _new_upload_doc(db, owner_id, filename)
    doc.file_size = len(data)
    doc.file_path = storage.save(owner_id, f"documents/{doc.id}", filename, data)
    db.commit()
    return doc, _queue(db, owner_id, doc, filename)


async def create_from_stream(db: Session, owner_id: str, filename: str, upload, max_bytes: int) -> tuple[Document, str]:
    """Streams an upload of any size (up to `max_bytes`) straight to disk, then queues processing."""
    doc = _new_upload_doc(db, owner_id, filename)
    try:
        doc.file_path, doc.file_size = await storage.save_stream(owner_id, f"documents/{doc.id}", filename, upload, max_bytes)
    except BaseException:
        db.rollback()
        raise
    if doc.file_size == 0:
        storage.delete(doc.file_path)
        db.rollback()
        raise extraction.ExtractionError("The file is empty")
    db.commit()
    return doc, _queue(db, owner_id, doc, filename)


def file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):  # streamed: an upload may be gigabytes
            h.update(chunk)
    return h.hexdigest()


def mark_duplicate(db: Session, doc: Document, digest: str) -> None:
    """Record the content hash and point at the earliest other document of this owner with identical content."""
    doc.content_hash = digest
    earlier = db.scalars(select(Document).where(Document.owner_id == doc.owner_id, Document.content_hash == digest, Document.id != doc.id)
                         .order_by(Document.created_at)).first()
    doc.duplicate_of = earlier.id if earlier else None


def _asset_sink(db: Session, document_id: str) -> assets.AssetSink:
    """Stores each picture as soon as it is found, so a book full of them never sits in memory."""
    db.execute(delete(DocumentAsset).where(DocumentAsset.document_id == document_id))
    db.commit()

    def store(asset_id, media_type, width, height, data):
        db.execute(insert(DocumentAsset).values(id=asset_id, document_id=document_id, media_type=media_type, width=width, height=height, data=data))
        db.commit()

    return assets.AssetSink(store)


def _mark_failed(document_id: str, reason: str) -> None:
    with SessionLocal() as db:
        doc = db.get(Document, document_id)
        if doc is not None and doc.status != "ready":
            db.execute(delete(DocumentAsset).where(DocumentAsset.document_id == doc.id))
            doc.status, doc.error, doc.author = "failed", reason[:500], "—"
            db.commit()


def _runner(config: dict):
    """Build the import job from its saved settings, so it can be retried or resumed after a restart."""
    document_id, filename = config["document_id"], config["filename"]

    def run(ctx: jobs.JobContext) -> dict:
        try:
            return _process(ctx, document_id, filename)
        except jobs.JobCancelled:
            _mark_failed(document_id, "Import cancelled")
            raise
        except storage.Missing as exc:
            reason = "The uploaded file is no longer on the server. Please upload it again."
            _mark_failed(document_id, reason)
            raise RuntimeError(reason) from exc
        except Exception as exc:
            # whatever went wrong, the book must not stay on "processing"
            _mark_failed(document_id, str(exc) or "The import failed")
            raise

    return run


jobs.register("document", _runner)


def _process(ctx: jobs.JobContext, document_id: str, filename: str) -> dict:
    ctx.update("Reading file", 10)
    with SessionLocal() as db:
        doc = db.get(Document, document_id)
        if doc is None:
            raise RuntimeError("Document was deleted during processing")
        path = storage.fetch(doc.file_path)
        mark_duplicate(db, doc, file_sha256(path))
        db.commit()  # release the write lock before the progress updater (another connection) writes the same job
        ctx.update("Extracting text", 30)
        sink = _asset_sink(db, doc.id)
        extracted = extraction.extract(filename, path, sink)  # reads from disk; large files are never loaded whole
        ctx.update("Splitting into chapters", 60)
        description, tags = describe(extracted.chapters)
        ctx.update("Analysing content", 80)  # before the first write: on SQLite a pending write would lock this update out
        write_chapters(db, doc, extracted.chapters)
        if extracted.title and len(extracted.title) > 3 and not extracted.title.lower().startswith(("microsoft", "untitled")):
            doc.title = extracted.title[:300]
        doc.author = (extracted.author or "Unknown author")[:200]
        doc.doc_type = extraction.guess_doc_type(extracted, filename)
        doc.description = description
        if extracted.truncated:
            doc.description = (
                "Note: this file is very large, so only the first part of its text was imported for reading. "
                "The full original file is stored and can be downloaded. " + description
            )
        doc.tags = tags
        if extracted.ocr:
            doc.description = ("Scanned document: the text was recognised with OCR and may contain errors. " + extracted.ocr_note + doc.description)[:900]
        if filename.lower().endswith(".epub") and not doc.cover_path:
            cover = covers.epub_cover(path)
            if cover:
                try:
                    doc.cover_path = covers.save_cover(doc.owner_id, doc.id, cover)
                except (ValueError, OSError, storage.StorageError):
                    pass
        doc.status = "ready"
        doc.error = None
        db.commit()
        ctx.update("Building search index", 95)
        library_search.index_document(db, doc)
        return {"document_id": doc.id, "chapters": len(extracted.chapters), "words": doc.word_count,
                "title": doc.title, "pictures": sink.count, "pictures_left_out": sink.skipped, "truncated": extracted.truncated, "duplicate_of": doc.duplicate_of}


def create_from_text(db: Session, owner_id: str, title: str, author: str, content: str, doc_type: str, tags: list[str]) -> Document:
    chapters = extraction.split_into_chapters(content)
    if not chapters:
        raise extraction.ExtractionError("The text is empty")
    doc = Document(
        owner_id=owner_id, title=title, author=author, doc_type=doc_type, file_format="TXT",
        file_size=len(content.encode()), status="ready", color=random.choice(COLORS), tags=tags,
    )
    db.add(doc)
    db.flush()
    write_chapters(db, doc, chapters)
    desc, auto_tags = describe(chapters)
    mark_duplicate(db, doc, hashlib.sha256(content.encode()).hexdigest())
    doc.description = desc
    if not tags:
        doc.tags = auto_tags
    db.commit()
    library_search.index_document(db, doc)
    db.refresh(doc)
    return doc
