"""Search across a reader's whole library by meaning and by wording, returning the exact paragraphs that match.

Every document is cut into passages of about 120 words (`index_document`), each with its chapter, paragraph and PDF page.
A query is scored two ways and blended:

  * wording: BM25, as a share of the best score a passage could reach for this query (0..1);
  * meaning: cosine similarity of sentence vectors (services/embeddings.py). PostgreSQL computes it with pgvector, SQLite with numpy.
    Both scan the reader's own passages exactly; an approximate index would lose results once filtered to one owner.

MEANING_WEIGHT was chosen on development questions only; `backend/benchmarks` measures the result on held-out ones.

Books in other languages: the question is translated into each language the library contains, so a Tamil question finds English
pages and the other way round. Non-English passages have no vectors and are matched by wording alone.
"""
from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass

import numpy as np
from sqlalchemy import Float, LargeBinary, case, delete, func, or_, select, type_coerce, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import Chapter, Document, Passage, new_id
from . import blocks, embeddings, languages, nlp, translate

log = logging.getLogger("readvibe.search")

INDEX_VERSION = f"1:{embeddings.MODEL_ID}"
TARGET_WORDS = 120
MAX_WORDS = 180  # a longer paragraph is cut at sentence ends
K1, B = 1.4, 0.75
MEANING_WEIGHT = 0.3
CANDIDATES = 60
MIN_COSINE = 0.38  # below this a passage that shares no word with the query is not about it
METHODS = ("hybrid", "keyword", "meaning")
_index_lock = threading.Lock()


# ─── Indexing ─────────────────────────────────────────────────────────────────
def _pieces(paragraph: str) -> list[str]:
    if len(paragraph.split()) <= MAX_WORDS:
        return [paragraph]
    out, buf, count = [], [], 0
    for s in nlp.sentences(paragraph) or [paragraph]:
        ws = s.split()
        for part in ([s] if len(ws) <= MAX_WORDS else [" ".join(ws[i:i + TARGET_WORDS]) for i in range(0, len(ws), TARGET_WORDS)]):
            n = len(part.split())
            if buf and count + n > TARGET_WORDS:
                out.append(" ".join(buf))
                buf, count = [], 0
            buf.append(part)
            count += n
    if buf:
        out.append(" ".join(buf))
    return out


def split_chapter(content: str) -> list[tuple[int, str]]:
    """(first paragraph index, passage text) in reading order."""
    out: list[tuple[int, str]] = []
    buf: list[str] = []
    start = count = 0
    for i, para in enumerate(nlp.paragraphs(content)):
        for piece in _pieces(" ".join(blocks.plain(para).split())):
            n = len(piece.split())
            if not n:
                continue
            if buf and count + n > TARGET_WORDS:
                out.append((start, " ".join(buf)))
                buf, count = [], 0
            if not buf:
                start = i
            buf.append(piece)
            count += n
    if buf:
        out.append((start, " ".join(buf)))
    return out


def index_document(db: Session, doc: Document) -> int:
    """(Re)build one document's passages. Commits. Returns how many were written."""
    with _index_lock:  # an upload and a search may want the same book indexed at the same moment
        if db.scalar(select(Document.index_version).where(Document.id == doc.id)) == INDEX_VERSION:
            return 0
        rows = []
        for ch in db.execute(select(Chapter.position, Chapter.title, Chapter.content, Chapter.paragraph_pages)
                             .where(Chapter.document_id == doc.id).order_by(Chapter.position)):
            language = languages.detect(ch.content, sample=1500)
            pages = ch.paragraph_pages or []
            for para, passage in split_chapter(ch.content):
                stems = [nlp.stem(w) for w in nlp.content_words(passage)]
                rows.append({"id": new_id(), "owner_id": doc.owner_id, "document_id": doc.id, "position": len(rows), "chapter_index": ch.position,
                             "paragraph_index": para, "page": pages[para] if para < len(pages) else None, "language": language, "text": passage,
                             "stems": "".join(f" {t} " for t in stems), "terms": len(stems), "embedding": None})
        embeddable = [r for r in rows if embeddings.supports(r["language"])]
        for r, v in zip(embeddable, embeddings.encode([r["text"] for r in embeddable])):
            r["embedding"] = v if v.any() else None
        try:
            db.execute(delete(Passage).where(Passage.document_id == doc.id))
            for i in range(0, len(rows), 500):
                db.execute(Passage.__table__.insert(), rows[i:i + 500])
            # a plain UPDATE: the ORM would also bump updated_at, which is part of the AI cache key
            db.execute(update(Document).where(Document.id == doc.id).values(index_version=INDEX_VERSION, updated_at=Document.updated_at)
                       .execution_options(synchronize_session=False))
            db.commit()
        except IntegrityError:  # another server process indexed it first, or the document was deleted meanwhile
            db.rollback()
            return 0
        return len(rows)


def _pending(owner_id: str | None = None):
    stmt = select(Document).where(Document.status == "ready", or_(Document.index_version.is_(None), Document.index_version != INDEX_VERSION))
    return stmt.where(Document.owner_id == owner_id) if owner_id else stmt


def ensure_indexed(db: Session, owner_id: str) -> None:
    for doc in db.scalars(_pending(owner_id)).all():
        index_document(db, doc)


def index_everything(session_factory) -> int:
    """Books added before search existed (or indexed with an older version), a few at a time. Runs in the background at startup."""
    done = 0
    while True:
        with session_factory() as db:
            batch = db.scalars(_pending().limit(5)).all()
            if not batch:
                return done
            for doc in batch:
                index_document(db, doc)
                done += 1


# ─── Ranking ──────────────────────────────────────────────────────────────────
@dataclass
class Hit:
    passage_id: str
    document_id: str
    chapter_index: int
    paragraph_index: int
    page: int | None
    text: str
    score: float
    wording: float
    meaning: float


def blend(wording: dict, meaning: dict, weight: float = MEANING_WEIGHT) -> list[tuple[object, float]]:
    """Combine two {key: 0..1} score maps, best first."""
    keys = wording.keys() | meaning.keys()
    scored = [(k, (1 - weight) * wording.get(k, 0.0) + weight * max(0.0, meaning.get(k, 0.0))) for k in keys]
    return sorted(scored, key=lambda kv: (-kv[1], str(kv[0])))


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _wording(db: Session, where: list, query: str, typing: bool = False) -> dict[str, float]:
    """BM25 over the passages selected by `where`, each score divided by the highest one possible for this query.

    The database does the scoring, so only the best rows travel. A term's frequency is how much shorter `stems` gets without it.
    `typing`: the query is still being typed, so its last word also matches longer words that start with it."""
    terms = list(dict.fromkeys(nlp.stem(w) for w in nlp.content_words(query)))[:24]
    if not terms:
        return {}
    marks = [f" {t}" if typing and t == terms[-1] else f" {t} " for t in terms]
    hits = [Passage.stems.like(_like(m), escape="\\") for m in marks]
    total, average, *df = db.execute(select(func.count(), func.avg(Passage.terms), *(func.sum(case((h, 1), else_=0)) for h in hits)).where(*where)).one()
    if not total or not any(df):
        return {}
    average = float(average) or 1.0
    idf = [math.log(1 + (total - n + 0.5) / (n + 0.5)) for n in map(int, df)]
    best = sum(idf) * (K1 + 1)
    norm = K1 * (1 - B) + K1 * B * Passage.terms / average
    size = func.length(Passage.stems)
    score = 0
    for mark, weight in zip(marks, idf):
        tf = (size - func.length(func.replace(Passage.stems, mark, ""))) * 1.0 / len(mark)
        score = score + weight * (K1 + 1) / best * tf / (tf + norm)
    score = score.label("score")
    rows = db.execute(select(Passage.id, score).where(*where, or_(*hits)).order_by(score.desc()).limit(CANDIDATES))
    return {pid: float(value) for pid, value in rows}


def _meaning(db: Session, where: list, query: str) -> dict[str, float]:
    vector = embeddings.encode([query])[0]
    if not vector.any():
        return {}
    where = [*where, Passage.embedding.is_not(None)]
    if db.get_bind().dialect.name == "postgresql":
        distance = Passage.embedding.op("<=>", return_type=Float())(vector)
        rows = db.execute(select(Passage.id, 1 - distance).where(*where).order_by(distance).limit(CANDIDATES))
        return {pid: float(sim) for pid, sim in rows}
    rows = db.execute(select(Passage.id, type_coerce(Passage.embedding, LargeBinary)).where(*where)).all()
    if not rows:
        return {}
    ids = [r[0] for r in rows]
    sims = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float32).reshape(len(rows), -1) @ vector
    return {ids[i]: float(sims[i]) for i in np.argsort(-sims)[:CANDIDATES]}


def search(db: Session, owner_id: str, query: str, k: int = 8, *, document_ids: list[str] | None = None, chapter_index: int | None = None,
           method: str = "hybrid", translate_query: bool = True, typing: bool = False) -> tuple[list[Hit], list[str]]:
    """The best passages for `query`, and notes about anything that could not be searched."""
    ensure_indexed(db, owner_id)
    scope = [Passage.owner_id == owner_id]
    if document_ids:
        scope.append(Passage.document_id.in_(document_ids))
    if chapter_index is not None:
        scope.append(Passage.chapter_index == chapter_index)
    asked = languages.detect(query)
    scores: dict[str, tuple[float, float, float]] = {}
    notes: list[str] = []
    for language in db.scalars(select(Passage.language).where(*scope).distinct()).all():
        q = query
        if language != asked:
            if not translate_query:
                continue
            try:
                q = translate.translate_one(query, language, asked)
            except translate.TranslateError:
                notes.append(f"Your {languages.get(language).name} books were not searched: the question could not be translated just now.")
                continue
        where = [*scope, Passage.language == language]
        wording = _wording(db, where, q, typing) if method != "meaning" else {}
        meaning = _meaning(db, where, q) if method != "keyword" and embeddings.supports(language) else {}
        meaning = {p: s for p, s in meaning.items() if s >= MIN_COSINE or p in wording}
        weight = {"keyword": 0.0, "meaning": 1.0}.get(method, MEANING_WEIGHT if embeddings.supports(language) else 0.0)
        for pid, score in blend(wording, meaning, weight)[:CANDIDATES]:
            scores[pid] = (score, wording.get(pid, 0.0), meaning.get(pid, 0.0))
    top = sorted(scores, key=lambda p: (-scores[p][0], p))[:k]
    rows = {p.id: p for p in db.scalars(select(Passage).where(Passage.id.in_(top)))} if top else {}
    hits = []
    for pid in top:
        p = rows[pid]
        s, w, m = scores[pid]
        hits.append(Hit(p.id, p.document_id, p.chapter_index, p.paragraph_index, p.page, p.text, round(s, 4), round(w, 4), round(m, 4)))
    return hits, notes


def citations(db: Session, hits: list[Hit]) -> list[dict]:
    """Hits as numbered sources the interface can open: document, chapter, paragraph, page and the passage itself."""
    docs = {d.id: d for d in db.execute(select(Document.id, Document.title, Document.author, Document.color).where(Document.id.in_({h.document_id for h in hits})))} if hits else {}
    titles = {(c.document_id, c.position): c.title for c in db.execute(
        select(Chapter.document_id, Chapter.position, Chapter.title).where(Chapter.document_id.in_({h.document_id for h in hits})))} if hits else {}
    return [{"n": i, "document_id": h.document_id, "document_title": docs[h.document_id].title, "author": docs[h.document_id].author,
             "chapter_index": h.chapter_index, "chapter_title": titles.get((h.document_id, h.chapter_index), ""), "paragraph_index": h.paragraph_index,
             "page": h.page, "text": h.text, "score": h.score, "wording": h.wording, "meaning": h.meaning} for i, h in enumerate(hits, 1)]
