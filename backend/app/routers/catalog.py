"""Import free, openly-licensed / public-domain books from Project Gutenberg and the Internet Archive.

The client sends only a source and an identifier; the server builds the download URL itself, so it can
never be pointed at an arbitrary host.
"""
import csv
import io
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ..deps import DB, CurrentUser
from ..serializers import document_out
from ..services import covers, extraction, ingest

router = APIRouter(prefix="/catalog", tags=["catalog"])

MAX_BYTES = 25 * 1024 * 1024
ARCHIVE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
START_MARK = re.compile(r"\*\*\* ?START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK[^\n]*\n", re.I)
END_MARK = re.compile(r"\*\*\* ?END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK", re.I)


class CatalogImport(BaseModel):
    source: Literal["gutenberg", "archive"]
    id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=300)
    author: str = Field(default="Unknown", max_length=200)
    tags: list[str] = []


def _fetch(urls: list[str]) -> str:
    last = "No readable text was found for this title"
    with httpx.Client(follow_redirects=True, timeout=45, headers={"User-Agent": "ReadVibe/1.0 (open-book import)"}) as client:
        for url in urls:
            try:
                with client.stream("GET", url) as res:
                    if res.status_code in (401, 403, 404):
                        last = "This title has no readable text, only scanned pages. Try another edition."
                        continue
                    if res.status_code != 200:
                        last = f"The source returned {res.status_code}"
                        continue
                    if res.url.host not in ("www.gutenberg.org", "gutenberg.org", "archive.org") and not res.url.host.endswith(".archive.org"):
                        last = "Unexpected redirect"
                        continue
                    data = bytearray()
                    for chunk in res.iter_bytes():
                        data += chunk
                        if len(data) > MAX_BYTES:
                            raise HTTPException(status_code=413, detail="This book is too large to import (25 MB limit)")
                    return data.decode("utf-8", errors="replace")
            except httpx.HTTPError:
                last = "Couldn't reach the source — try again shortly"
    raise HTTPException(status_code=502, detail=last)


MAX_COVER = 3 * 1024 * 1024
COVER_HOSTS = ("www.gutenberg.org", "gutenberg.org", "archive.org")


def _fetch_cover(urls: list[str]) -> bytes | None:
    """The title's own cover image. URLs are built by the server from the id (never supplied by the client), the final host is
    re-checked after redirects, and the bytes are verified to be an image before anything is stored. Best effort: no cover is fine."""
    try:
        with httpx.Client(follow_redirects=True, timeout=8, headers={"User-Agent": "ReadVibe/1.0 (open-book import)"}) as client:
            for url in urls:
                try:
                    res = client.get(url)
                except httpx.HTTPError:
                    continue
                host = res.url.host
                if res.status_code != 200 or not (host in COVER_HOSTS or host.endswith(".archive.org")):
                    continue
                data = res.content
                if 0 < len(data) <= MAX_COVER and covers.sniff(data):
                    return data
    except Exception:  # noqa: BLE001 - covers are decoration; never fail an import over one
        return None
    return None


def _strip_gutenberg(text: str) -> str:
    start = START_MARK.search(text)
    if start:
        text = text[start.end():]
    end = END_MARK.search(text)
    if end:
        text = text[: end.start()]
    return text.strip()


@router.post("/import", status_code=201)
def import_book(body: CatalogImport, user: CurrentUser, db: DB):
    if body.source == "gutenberg":
        if not body.id.isdigit():
            raise HTTPException(status_code=400, detail="Invalid Project Gutenberg id")
        n = int(body.id)
        text = _strip_gutenberg(_fetch([
            f"https://www.gutenberg.org/cache/epub/{n}/pg{n}.txt",
            f"https://www.gutenberg.org/ebooks/{n}.txt.utf-8",
        ]))
        tags = body.tags or ["Project Gutenberg"]
        cover_urls = [f"https://www.gutenberg.org/cache/epub/{n}/pg{n}.cover.medium.jpg"]
    else:
        if not ARCHIVE_ID.match(body.id):
            raise HTTPException(status_code=400, detail="Invalid Internet Archive identifier")
        text = _fetch([f"https://archive.org/download/{body.id}/{body.id}_djvu.txt"]).strip()
        tags = body.tags or ["Internet Archive"]
        cover_urls = [f"https://archive.org/services/img/{body.id}"]
    if len(text) < 200:
        raise HTTPException(status_code=422, detail="This title has no readable text available")
    try:
        doc = ingest.create_from_text(db, user.id, body.title, body.author, text, "BOOK", tags[:6])
    except extraction.ExtractionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    data = _fetch_cover(cover_urls)
    if data:
        try:
            doc.cover_path = covers.save_cover(user.id, doc.id, data)
            db.commit()
        except (ValueError, OSError):
            db.rollback()
    return document_out(doc)


# ─── Live catalogue feeds (proxied: Gutendex rejects browser requests that carry an Origin header) ───
_cache: dict[str, tuple[float, dict]] = {}
CACHE_SECONDS = 15 * 60
UA = {"User-Agent": "ReadVibe/1.0 (open-book catalogue)"}


def _get_json(url: str, params: dict | None = None, timeout: float = 25, attempts: int = 3) -> dict:
    key = url + repr(sorted((params or {}).items()))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    data, exc = None, None
    for attempt in range(attempts):  # the free upstreams occasionally drop a request
        try:
            res = httpx.get(url, params=params, headers=UA, timeout=timeout, follow_redirects=True)
            res.raise_for_status()
            data = res.json()
            break
        except (httpx.HTTPError, ValueError) as e:
            exc = e
            if attempt + 1 < attempts:
                time.sleep(0.6 * (attempt + 1))
    if data is None:
        if hit:  # serve stale rather than fail
            return hit[1]
        raise HTTPException(status_code=502, detail="The catalogue is unavailable right now") from exc
    if len(_cache) > 200:
        _cache.clear()
    _cache[key] = (time.time(), data)
    return data


# ─── Project Gutenberg fallback ─────────────────────────────────────────────────
# Gutendex is a volunteer-run mirror and is sometimes very slow or down. Gutenberg publishes its whole catalogue as
# one static CSV; when Gutendex doesn't answer quickly we search that file locally and return the same JSON shape.
PG_CSV = "https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv"
PG_PAGE = 32
_pg: dict = {"rows": None, "at": 0.0}
_pg_lock = threading.Lock()
_YEARS = re.compile(r",?\s*-?\d{3,4}\??\s*-\s*(\d{3,4}\??)?\s*$")


def _pg_load() -> None:
    """Download + parse the catalogue (the file is ~21 MB and Gutenberg serves it slowly, so this runs off-request)."""
    try:
        res = httpx.get(PG_CSV, headers=UA, timeout=300, follow_redirects=True)
        res.raise_for_status()
        rows = []
        for r in csv.DictReader(io.StringIO(res.text)):
            if r.get("Type") != "Text" or "en" not in (r.get("Language") or "").split(";"):
                continue
            title = (r.get("Title") or "").split("\n")[0].strip()
            author = _YEARS.sub("", (r.get("Authors") or "").split(";")[0].strip())
            subjects = (r.get("Subjects") or "")[:200]
            if title and r.get("Text#", "").isdigit():
                rows.append((int(r["Text#"]), title, author, subjects, "", r.get("Issued", ""), f"{title} {author}".lower(), f"{subjects} {r.get('Bookshelves') or ''}".lower()[:400]))
        _pg.update(rows=rows, at=time.time())
    except (httpx.HTTPError, csv.Error):
        pass  # try again on a later request
    finally:
        _pg["loading"] = False


def _pg_rows() -> list[tuple] | None:
    """The parsed catalogue, or None while it is still loading (a background load is started on first use / daily)."""
    with _pg_lock:
        fresh = _pg["rows"] is not None and time.time() - _pg["at"] < 24 * 3600
        if not fresh and not _pg.get("loading"):
            _pg["loading"] = True
            threading.Thread(target=_pg_load, name="pg-catalogue", daemon=True).start()
        return _pg["rows"]


def _pg_search(params: dict) -> dict:
    rows = _pg_rows()
    if rows is None:
        raise HTTPException(status_code=503, detail="The e-book catalogue is warming up — try again in a minute")
    q = str(params.get("search", "")).lower().split()
    topic = str(params.get("topic", "")).lower()
    hits = [r for r in rows if all(t in r[6] for t in q) and (not topic or topic in r[7])]
    if params.get("sort") == "descending":
        hits.sort(key=lambda r: -r[0])
    else:  # no download counts offline: exact title hits first, then the older classics
        phrase = " ".join(q)
        hits.sort(key=lambda r: (0 if phrase and phrase in r[1].lower() else 1, r[0]))
    page = max(1, int(params.get("page", 1)))
    start = (page - 1) * PG_PAGE
    chunk = hits[start:start + PG_PAGE]
    return {
        "count": len(hits),
        "next": "more" if start + PG_PAGE < len(hits) else None,
        "results": [{
            "id": r[0], "title": r[1], "authors": [{"name": r[2]}] if r[2] else [],
            "subjects": [s.strip() for s in r[3].split(";")[:3] if s.strip()], "issued": r[5], "download_count": 0,
            "formats": {"image/jpeg": f"https://www.gutenberg.org/cache/epub/{r[0]}/pg{r[0]}.cover.medium.jpg"},
        } for r in chunk],
    }


_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="catalog")
GUTENDEX_BUDGET = 8  # seconds to wait while the static catalogue is still loading
GUTENDEX_QUICK = 2  # seconds to wait once the static catalogue can answer instead


def _gutendex(params: dict) -> dict:
    """Gutendex first (it has download counts); the static catalogue when it is slow or down.

    The wait is a hard deadline (a per-read timeout resets on every byte a slow server drips out). A request that
    misses it keeps running in the pool and fills the cache, so the same query is instant next time.
    """
    budget = GUTENDEX_BUDGET if _pg_rows() is None else min(GUTENDEX_QUICK, GUTENDEX_BUDGET)  # also warms the fallback
    fut = _pool.submit(_get_json, "https://gutendex.com/books/", params, 25, 1)
    try:
        return fut.result(timeout=budget)
    except (FutureTimeout, HTTPException):
        return _pg_search(params)



@router.get("/gutenberg")
def gutenberg(user: CurrentUser, q: str = Query("", max_length=120), topic: str = Query("", max_length=60),
              page: int = Query(1, ge=1, le=500), sort: Literal["popular", "descending"] = "popular"):
    params: dict = {"page": page}
    if sort != "popular":
        params["sort"] = sort
    if q:
        params["search"] = q
    if topic:
        params["topic"] = topic
    return _gutendex(params)


@router.get("/new")
def new_arrivals(user: CurrentUser):
    """Newest Gutenberg additions, newest LibriVox recordings and the current top podcasts (fetched in parallel)."""
    jobs = {
        "gutenberg": lambda: _gutendex({"sort": "descending", "languages": "en"}),
        "librivox": lambda: _get_json("https://archive.org/advancedsearch.php", {
            "q": "collection:librivoxaudio AND mediatype:audio", "fl[]": ["identifier", "title", "creator", "addeddate", "downloads"],
            "sort[]": "addeddate desc", "rows": 24, "output": "json",
        }, 12, 2),
        "podcasts": lambda: _get_json("https://rss.marketingtools.apple.com/api/v2/us/podcasts/top/24/podcasts.json", None, 12, 2),
    }
    futures = {name: _pool.submit(fn) for name, fn in jobs.items()}
    out: dict = {}
    for name, fut in futures.items():
        try:
            out[name] = fut.result(timeout=30)
        except (HTTPException, FutureTimeout):
            out[name] = None
    return out
