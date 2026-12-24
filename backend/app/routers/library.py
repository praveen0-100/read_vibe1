"""Questions and searches that span every book in the reader's library."""
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from ..database import SessionLocal
from ..deps import DB, CurrentUser, get_owned_document
from ..schemas import ChatTurn
from ..services import library_answer, library_search, sse

router = APIRouter(prefix="/library", tags=["library"])


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    document_ids: list[str] = Field(default_factory=list, max_length=100)
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)
    reply_language: str | None = Field(default=None, min_length=2, max_length=5)


@router.get("/search")
def search(user: CurrentUser, db: DB, q: str = Query(min_length=2, max_length=300), limit: int = Query(default=8, ge=1, le=30),
           method: Literal["hybrid", "keyword", "meaning"] = "hybrid", document_id: str | None = None):
    if document_id:
        get_owned_document(db, user, document_id)
    hits, notes = library_search.search(db, user.id, q, limit, method=method, document_ids=[document_id] if document_id else None)
    return {"query": q, "method": method, "results": library_search.citations(db, hits), "notes": notes}


@router.post("/ask")
def ask(body: AskIn, user: CurrentUser, db: DB):
    """Server-sent events: `sources`, then `delta` / `reset` while the answer is written, then `done`."""
    for d in body.document_ids:
        get_owned_document(db, user, d)
    owner_id, history = user.id, [t.model_dump() for t in body.history]

    def work(emit):
        with SessionLocal() as own:
            library_answer.answer(own, owner_id, body.question.strip(), document_ids=body.document_ids or None, history=history,
                                  reply_language=body.reply_language, emit=emit)

    return sse.stream(work)
