"""Research Lab: web capture, idea lab, insights, plagiarism screening, natural-voice editing and the submission pack.

Mounted under /research next to routers/research.py. Per-project extras live in `ResearchProject.workspace` (JSON).
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from ..deps import DB, CurrentUser
from ..models import Document, Reference
from ..schemas import (
    CoverLetterIn,
    DoiIn,
    IdeaIn,
    IntegrityIn,
    ReferenceCreate,
    RewriteIn,
    VoiceIn,
    WebIngestIn,
    WebSearchIn,
    WorkspaceIn,
)
from ..serializers import SECTION_KEYS, reference_out, research_out, workspace_out
from ..services import ideation, llm, plagiarism, refexport, research, submission, voice, webscrape
from .research import _project

router = APIRouter(prefix="/research", tags=["research-lab"])
MAX_PAGES = 25


def _ws(p) -> dict:
    return dict(p.workspace or {})


def _save(db, p, ws: dict) -> None:
    p.workspace = ws
    p.updated_at = datetime.now(timezone.utc)
    db.commit()


def _pages(p) -> list[dict]:
    return list(_ws(p).get("pages") or [])


def page_out(pg: dict, *, full: bool = False) -> dict:
    out = {k: pg.get(k) for k in ("id", "url", "title", "authors", "year", "venue", "doi", "site", "kind", "abstract", "keywords", "analysis", "added_at", "reference_id")}
    out["words"] = len((pg.get("text") or "").split())
    out["excerpt"] = (pg.get("abstract") or (pg.get("text") or "")[:400]).strip()[:400]
    if full:
        out["text"] = pg.get("text") or ""
    return out


def _section_texts(p, keys: list[str] | None = None) -> dict[str, tuple[str, str]]:
    out = {}
    for k in keys or SECTION_KEYS:
        if k not in SECTION_KEYS:
            continue
        text = ((p.sections or {}).get(k) or {}).get("content", "")
        if text.strip():
            out[k] = (research.SECTION_TITLES[k], text)
    return out


# ─── Web capture ──────────────────────────────────────────────────────────────
@router.post("/{project_id}/web/search")
def web_search(project_id: str, body: WebSearchIn, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    results, warnings = webscrape.search_web(body.query, body.limit)
    have = {pg.get("url") for pg in _pages(p)}
    for r in results:
        r["captured"] = r["url"] in have
    return {"query": body.query, "results": results, "warnings": warnings}


def _capture_one(url: str) -> tuple[str, dict | None, str | None]:
    try:
        return url, webscrape.capture(url), None
    except webscrape.ScrapeError as exc:
        return url, None, str(exc)
    except Exception:  # a parser bug must not take the batch down
        return url, None, "That page could not be read"


@router.post("/{project_id}/web/ingest")
def web_ingest(project_id: str, body: WebIngestIn, user: CurrentUser, db: DB):
    """Capture web addresses (or a pasted text) into the project and analyse them."""
    p = _project(db, user, project_id)
    ws = _ws(p)
    pages = list(ws.get("pages") or [])
    known = {pg.get("url") for pg in pages if pg.get("url")}
    urls = [u.strip() for u in body.urls if u and u.strip()]
    if not urls and not (body.text or "").strip():
        raise HTTPException(status_code=422, detail="Give at least one web address or some text")
    captured: list[tuple[str, dict | None, str | None]] = []
    if (body.text or "").strip():
        try:
            captured.append(("pasted text", webscrape.from_text(body.text, body.title or ""), None))
        except webscrape.ScrapeError as exc:
            captured.append(("pasted text", None, str(exc)))
    todo = []
    for u in urls:
        try:
            todo.append(webscrape.normalize_url(u))
        except webscrape.ScrapeError as exc:
            captured.append((u, None, str(exc)))
    todo = [u for u in dict.fromkeys(todo)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        captured += list(pool.map(_capture_one, [u for u in todo if u not in known]))
    added, errors = [], []
    for url, page, err in captured:
        if err or not page:
            errors.append({"url": url, "error": err or "Nothing was captured"})
            continue
        if len(pages) >= MAX_PAGES:
            errors.append({"url": url, "error": f"A project holds up to {MAX_PAGES} captured pages. Remove one first."})
            continue
        page["id"] = uuid4().hex[:10]
        page["analysis"] = webscrape.analyze(page["text"], page["title"], page.get("abstract") or "")
        page["added_at"] = datetime.now(timezone.utc).isoformat()
        page["reference_id"] = None
        pages.append(page)
        added.append(page)
    for u in todo:
        if u in known:
            errors.append({"url": u, "error": "Already captured"})
    if added:
        ws["pages"] = pages
        _save(db, p, ws)
    return {"added": [page_out(pg) for pg in added], "errors": errors, "total": len(pages)}


@router.get("/{project_id}/web/pages")
def web_pages(project_id: str, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    return {"pages": [page_out(pg) for pg in _pages(p)]}


@router.get("/{project_id}/web/pages/{page_id}")
def web_page(project_id: str, page_id: str, user: CurrentUser, db: DB):
    pg = next((x for x in _pages(_project(db, user, project_id)) if x["id"] == page_id), None)
    if not pg:
        raise HTTPException(status_code=404, detail="Page not found")
    return page_out(pg, full=True)


@router.delete("/{project_id}/web/pages/{page_id}", status_code=204)
def web_page_delete(project_id: str, page_id: str, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    ws = _ws(p)
    kept = [x for x in ws.get("pages") or [] if x["id"] != page_id]
    if len(kept) == len(ws.get("pages") or []):
        raise HTTPException(status_code=404, detail="Page not found")
    ws["pages"] = kept
    _save(db, p, ws)


@router.post("/{project_id}/web/pages/{page_id}/promote", status_code=201)
def web_page_promote(project_id: str, page_id: str, user: CurrentUser, db: DB):
    """Turn a captured page into a citable reference."""
    p = _project(db, user, project_id)
    ws = _ws(p)
    pages = list(ws.get("pages") or [])
    pg = next((x for x in pages if x["id"] == page_id), None)
    if not pg:
        raise HTTPException(status_code=404, detail="Page not found")
    existing = next((r for r in p.references if research._norm_title(r.title) == research._norm_title(pg["title"])), None)
    if existing:
        return {"reference": reference_out(existing), "project": research_out(p), "already": True}
    ref = Reference(
        project_id=p.id, title=pg["title"][:500], authors=pg.get("authors") or [], year=pg.get("year"), venue=pg.get("venue") or pg.get("site"),
        url=pg.get("url"), doi=pg.get("doi"), abstract=pg.get("abstract") or (pg.get("analysis") or {}).get("summary"),
        provider="Web capture", publication_type="Web page" if pg.get("kind") == "html" else "Article", relevance=0.6, included=True,
        summary=(pg.get("analysis") or {}).get("summary"),
    )
    p.references.append(ref)
    pg["reference_id"] = ref.id
    ws["pages"] = pages
    if p.status == "exploring":
        p.status = "drafting"
    _save(db, p, ws)
    return {"reference": reference_out(ref), "project": research_out(p), "already": False}


@router.post("/{project_id}/references/doi", status_code=201)
def add_by_doi(project_id: str, body: DoiIn, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    try:
        data = refexport.fetch_doi(body.doi)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if any(research._norm_title(r.title) == research._norm_title(data["title"]) for r in p.references):
        raise HTTPException(status_code=409, detail="That paper is already in your references")
    base = ReferenceCreate.model_validate(data).model_dump()
    ref = Reference(project_id=p.id, **base, citations=data["citations"], relevance=data["relevance"], provider="Crossref",
                    publication_type=data["publication_type"][:40], open_access=data["open_access"], included=True)
    p.references.append(ref)
    if p.status == "exploring":
        p.status = "drafting"
    db.commit()
    return {"reference": reference_out(ref), "project": research_out(p)}


# ─── Idea lab & insights ──────────────────────────────────────────────────────
@router.post("/{project_id}/ideas")
def idea_lab(project_id: str, body: IdeaIn, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    out = ideation.ideate(p, _pages(p), body.focus)
    ws = _ws(p)
    ws["ideas"] = {**{k: v for k, v in out.items() if k != "insights"}, "generated_at": datetime.now(timezone.utc).isoformat()}
    if out.get("keywords") and not ws.get("keywords"):
        ws["keywords"] = out["keywords"][:6]
    _save(db, p, ws)
    return out


@router.get("/{project_id}/insights")
def insights(project_id: str, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    recs = ideation.source_records(p, _pages(p))
    out = ideation.insights(recs)
    out["unexplored"] = [{"a": a, "b": b} for a, b in ideation.unexplored_pairs(recs)]
    return out


# ─── Plagiarism screening ─────────────────────────────────────────────────────
def _collect_sources(db, user, p, body: IntegrityIn) -> list[dict]:
    items = []
    # a page promoted to a reference is already covered by its full text, so its short reference copy is skipped
    promoted = {pg.get("reference_id") for pg in _pages(p)} - {None} if body.include_pages else set()
    for r in p.references:
        if r.id in promoted:
            continue
        text = " ".join(x for x in (r.title, r.abstract, r.summary) if x)
        items.append({"label": r.title, "kind": "reference", "text": text, "url": r.url or (f"https://doi.org/{r.doi}" if r.doi else None), "ref": r.id})
    seen = set()
    for doc_id in p.source_document_ids or []:
        d = db.get(Document, doc_id)
        if d and d.owner_id == user.id:
            seen.add(d.id)
            items.append({"label": d.title, "kind": "upload", "text": "\n\n".join(c.content for c in d.chapters)})
    if body.include_pages:
        for pg in _pages(p):
            items.append({"label": pg["title"], "kind": "web", "text": pg.get("text", ""), "url": pg.get("url")})
    if body.include_library:
        rows = db.scalars(select(Document).where(Document.owner_id == user.id).order_by(Document.updated_at.desc()).limit(30))
        for d in rows:
            if d.id not in seen:
                items.append({"label": d.title, "kind": "library", "text": "\n\n".join(c.content for c in d.chapters)})
    return items


@router.post("/{project_id}/integrity/check")
def integrity_check(project_id: str, body: IntegrityIn, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    sections = _section_texts(p, body.sections)
    if not sections:
        raise HTTPException(status_code=422, detail="Draft or write some text first, then run the check")
    items = _collect_sources(db, user, p, body)
    report = plagiarism.check(sections, plagiarism.build_sources(items))
    online = {"queried": 0, "found": 0, "note": None}
    if body.online:
        extra, online = plagiarism.online_sources(report)
        if extra:
            report = plagiarism.check(sections, plagiarism.build_sources(items + extra))
    report["online"] = online
    s = report["summary"]
    ws = _ws(p)
    history = list(ws.get("integrity") or [])
    history.append({**{k: s[k] for k in ("similarity", "originality", "attributed", "quoted", "risk", "sources_checked", "checked_at", "words")},
                    "online": bool(body.online and online.get("found"))})
    ws["integrity"] = history[-12:]
    _save(db, p, ws)
    return report


@router.post("/{project_id}/integrity/rewrite")
def integrity_rewrite(project_id: str, body: RewriteIn, user: CurrentUser, db: DB):
    _project(db, user, project_id)
    suggestions = []
    if llm.available():
        try:
            text = llm.complete_text(
                "You help scholars restate passages in their own words while keeping the meaning and every citation marker. Never add facts.",
                [{"role": "user", "content": "Rewrite this sentence in clearly different wording and sentence structure, same meaning, same [n] markers. "
                  + (f"It is too close to this source sentence:\n{body.match}\n\n" if body.match else "") + f"Sentence:\n{body.sentence}\n\nReturn only the rewritten sentence."}],
                max_tokens=400)
            suggestions.append({"text": text.strip().strip('"'), "engine": "ai"})
        except llm.LLMUnavailable:
            pass
    suggestions.append({"text": plagiarism.local_restructure(body.sentence), "engine": "local"})
    return {
        "suggestions": suggestions,
        "advice": ["Read the source, close it, and explain the idea from memory, then check the facts.",
                   "If the exact wording matters, put it in quotation marks and cite the page.",
                   "A paraphrase of someone's idea still needs a citation."],
    }


# ─── Natural voice ────────────────────────────────────────────────────────────
def _voice_text(p, body: VoiceIn) -> str:
    if body.text and body.text.strip():
        return body.text
    if body.section:
        if body.section not in SECTION_KEYS:
            raise HTTPException(status_code=404, detail="Unknown section")
        return ((p.sections or {}).get(body.section) or {}).get("content", "")
    return "\n\n".join(t for _, t in _section_texts(p).values())


@router.post("/{project_id}/voice/analyze")
def voice_analyze(project_id: str, body: VoiceIn, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    return voice.analyze(_voice_text(p, body))


@router.post("/{project_id}/voice/polish")
def voice_polish(project_id: str, body: VoiceIn, user: CurrentUser, db: DB):
    """Returns an edited version for the author to review; nothing is saved until they apply it."""
    p = _project(db, user, project_id)
    text = _voice_text(p, body)
    if len(text.split()) < 15:
        raise HTTPException(status_code=422, detail="There is not enough text to edit yet")
    notes = body.style_notes or _ws(p).get("voice_notes", "")
    edited, engine = voice.polish(text, style_notes=notes, level=body.level, topic=p.topic)
    return {"text": edited, "engine": engine, "before": voice.analyze(text), "after": voice.analyze(edited), "changed": edited.strip() != text.strip()}


# ─── Submission pack ──────────────────────────────────────────────────────────
@router.put("/{project_id}/workspace")
def update_workspace(project_id: str, body: WorkspaceIn, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    ws = _ws(p)
    data = body.model_dump(exclude_unset=True)
    if "venue" in data:
        if data["venue"] not in submission.VENUES:
            raise HTTPException(status_code=422, detail="Unknown venue type")
        ws["venue"] = data["venue"]
    if "keywords" in data:
        ws["keywords"] = [k.strip()[:60] for k in data["keywords"] or [] if k.strip()]
    if "checks" in data:
        valid = {i for i, _ in submission.MANUAL}
        ws["checks"] = {**(ws.get("checks") or {}), **{k: bool(v) for k, v in (data["checks"] or {}).items() if k in valid}}
    if "ai_uses" in data:
        ws["ai_uses"] = [u for u in data["ai_uses"] or [] if u in ("drafting", "language", "search", "analysis", "citations")]
    if "voice_notes" in data:
        ws["voice_notes"] = (data["voice_notes"] or "").strip()
    _save(db, p, ws)
    return workspace_out(p)


@router.get("/{project_id}/readiness")
def readiness(project_id: str, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    ws = _ws(p)
    integrity = (ws.get("integrity") or [None])[-1]
    out = submission.readiness(p, ws.get("venue", "journal"), ws.get("checks") or {}, integrity, ws.get("keywords") or [])
    out["venues"] = [{"id": k, "label": v["label"]} for k, v in submission.VENUES.items()]
    out["suggested_keywords"] = submission.suggest_keywords(p)
    return out


@router.post("/{project_id}/reviewers")
def reviewers(project_id: str, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    ws = _ws(p)
    ready = submission.readiness(p, ws.get("venue", "journal"), ws.get("checks") or {}, (ws.get("integrity") or [None])[-1], ws.get("keywords") or [])
    if not any(((p.sections or {}).get(k) or {}).get("content", "").strip() for k in SECTION_KEYS):
        raise HTTPException(status_code=422, detail="Draft at least one section before asking for a review")
    return {**submission.simulate_review(p, ready), "note": "A simulated review to help you prepare. Real reviewers will differ."}


@router.post("/{project_id}/cover-letter")
def cover_letter(project_id: str, body: CoverLetterIn, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    text, engine = submission.cover_letter(p, user.name, body.venue_name, body.notes)
    return {"text": text, "engine": engine}


@router.get("/{project_id}/disclosure")
def disclosure(project_id: str, user: CurrentUser, db: DB):
    p = _project(db, user, project_id)
    ws = _ws(p)
    return {"text": submission.disclosure(p, user.name, ws.get("ai_uses") or ["language"], (ws.get("integrity") or [None])[-1]),
            "note": "Check your venue's policy on AI-assisted writing. Many require this statement, and some limit what is allowed."}
