"""Quizzes: saved question sets the AI writes from a document, you reword with a prompt, or you write by hand."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..deps import DB, CurrentUser, get_owned, get_owned_document
from ..models import Quiz, utcnow
from ..serializers import iso
from ..services import coach
from ..services import quizzes as svc

router = APIRouter(prefix="/quizzes", tags=["quizzes"])


class QuestionIn(BaseModel):
    type: Literal["multiple_choice", "true_false", "short_answer"] = "multiple_choice"
    question: str = Field(max_length=1000)
    options: list[str] = Field(default_factory=list, max_length=6)
    correct: int = 0
    explanation: str = Field(default="", max_length=1500)
    answer: str = Field(default="", max_length=1500)


class QuizIn(BaseModel):
    title: str = Field(default="Untitled quiz", min_length=1, max_length=200)
    document_id: str | None = None
    questions: list[QuestionIn] = Field(default_factory=list, max_length=svc.MAX_QUESTIONS)
    source: dict | None = None


class QuizPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    questions: list[QuestionIn] | None = Field(default=None, max_length=svc.MAX_QUESTIONS)


class GenerateIn(BaseModel):
    document_id: str
    chapter_index: int | None = None
    count: int = Field(default=8, ge=2, le=20)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    focus: str = Field(default="", max_length=300)
    kinds: list[str] = Field(default_factory=list)
    title: str | None = Field(default=None, max_length=200)


class PromptIn(BaseModel):
    prompt: str = Field(min_length=1, max_length=600)


class AnswerIn(BaseModel):
    id: int
    choice: int | None = None  # the option picked
    score: float | None = Field(default=None, ge=0, le=1)  # a written answer's mark


class AttemptIn(BaseModel):
    score: int = Field(ge=0)
    total: int = Field(ge=1)
    answers: list[AnswerIn] = Field(default_factory=list, max_length=svc.MAX_QUESTIONS)


def _out(q: Quiz, full: bool = True) -> dict:
    attempts = q.attempts or []
    best = max((a["score"] / a["total"] for a in attempts if a.get("total")), default=None)
    base = {"id": q.id, "title": q.title, "document_id": q.document_id, "count": len(q.questions or []), "source": q.source or {},
            "attempts": len(attempts), "best": best, "last": attempts[-1] if attempts else None, "updated_at": iso(q.updated_at), "created_at": iso(q.created_at)}
    return {**base, "questions": q.questions or []} if full else base


@router.get("")
def list_quizzes(user: CurrentUser, db: DB):
    rows = db.scalars(select(Quiz).where(Quiz.owner_id == user.id).order_by(Quiz.updated_at.desc())).all()
    return {"items": [_out(q, full=False) for q in rows]}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_quiz(body: QuizIn, user: CurrentUser, db: DB):
    if body.document_id:
        get_owned_document(db, user, body.document_id)
    q = Quiz(owner_id=user.id, title=body.title.strip(), document_id=body.document_id,
             questions=svc.clean_questions([x.model_dump() for x in body.questions]), source=body.source or {"kind": "manual"})
    db.add(q)
    db.commit()
    db.refresh(q)
    return _out(q)


@router.post("/generate", status_code=status.HTTP_201_CREATED)
def generate_quiz(body: GenerateIn, user: CurrentUser, db: DB):
    doc = get_owned_document(db, user, body.document_id)
    made = svc.generate(doc, body.chapter_index, body.count, body.difficulty, body.focus, body.kinds)
    if not made["questions"]:
        raise HTTPException(status_code=422, detail="That text is too short to build a quiz from. Try the whole document or add questions by hand.")
    q = Quiz(owner_id=user.id, document_id=doc.id, title=(body.title or made["title"]).strip(), questions=made["questions"],
             source={"kind": "ai", "engine": made["engine"], "difficulty": body.difficulty, "focus": body.focus})
    db.add(q)
    db.commit()
    db.refresh(q)
    return _out(q)


@router.get("/{quiz_id}")
def get_quiz(quiz_id: str, user: CurrentUser, db: DB):
    return _out(get_owned(db, Quiz, user, quiz_id, "Quiz"))


@router.patch("/{quiz_id}")
def update_quiz(quiz_id: str, body: QuizPatch, user: CurrentUser, db: DB):
    q = get_owned(db, Quiz, user, quiz_id, "Quiz")
    if body.title is not None:
        q.title = body.title.strip()
    if body.questions is not None:
        q.questions = svc.clean_questions([x.model_dump() for x in body.questions])
    q.updated_at = utcnow()
    db.commit()
    return _out(q)


@router.post("/{quiz_id}/ai-edit")
def ai_edit(quiz_id: str, body: PromptIn, user: CurrentUser, db: DB):
    """Reword, harden, extend or trim the quiz from a prompt. The result is returned (and saved) so the editor can show it."""
    q = get_owned(db, Quiz, user, quiz_id, "Quiz")
    doc = get_owned_document(db, user, q.document_id) if q.document_id else None
    try:
        result = svc.revise(doc, q.questions or [], body.prompt)
    except svc.QuizError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    q.questions = result["questions"]
    if result.get("title"):
        q.title = result["title"]
    q.updated_at = utcnow()
    db.commit()
    return {**_out(q), "engine": result["engine"]}


@router.post("/{quiz_id}/attempts")
def record_attempt(quiz_id: str, body: AttemptIn, user: CurrentUser, db: DB):
    q = get_owned(db, Quiz, user, quiz_id, "Quiz")
    if body.score > body.total:
        raise HTTPException(status_code=422, detail="score can't be higher than total")
    q.attempts = [*(q.attempts or []), {"score": body.score, "total": body.total, "at": iso(utcnow())}][-50:]
    marked = coach.record_answers(db, user.id, q, [a.model_dump() for a in body.answers])
    db.commit()
    return {**_out(q, full=False), "answers": marked}


@router.delete("/{quiz_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_quiz(quiz_id: str, user: CurrentUser, db: DB):
    db.delete(get_owned(db, Quiz, user, quiz_id, "Quiz"))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
