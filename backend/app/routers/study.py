"""Study: spaced-repetition flashcards (SM-2) built from highlights, documents or by hand, and the study coach."""
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..deps import DB, CurrentUser, get_owned, get_owned_document
from ..models import Card, Highlight, Quiz, ReviewLog, StudyPlan, aware, utcnow
from ..serializers import iso
from ..services import coach, nlp, srs
from ..services import quizzes as quiz_service

router = APIRouter(prefix="/study", tags=["study"])


class CardIn(BaseModel):
    front: str = Field(min_length=1, max_length=2000)
    back: str = Field(min_length=1, max_length=4000)
    document_id: str | None = None
    word: bool = False  # vocabulary saved while reading; saving the same word of a book again returns the card it already has
    chapter_index: int | None = Field(default=None, ge=0)
    paragraph_index: int | None = Field(default=None, ge=0)


class FromDocIn(BaseModel):
    document_id: str
    count: int = Field(default=10, ge=1, le=40)


class ReviewIn(BaseModel):
    grade: Literal["again", "hard", "good", "easy"]


class CardPatch(BaseModel):
    suspended: bool | None = None
    front: str | None = Field(default=None, min_length=1, max_length=2000)
    back: str | None = Field(default=None, min_length=1, max_length=4000)


def card_out(c: Card) -> dict:
    return {"id": c.id, "document_id": c.document_id, "front": c.front, "back": c.back, "source": c.source or {},
            "ease": c.ease, "interval_days": c.interval_days, "reps": c.reps, "lapses": c.lapses, "due_at": iso(c.due_at),
            "suspended": c.suspended, "mature": c.interval_days >= srs.MATURE_DAYS}


def _existing_sources(db, user_id: str, key: str) -> set:
    return {(c.source or {}).get(key) for c in db.scalars(select(Card).where(Card.owner_id == user_id)) if (c.source or {}).get(key)}


@router.post("/cards", status_code=201)
def create_card(body: CardIn, user: CurrentUser, db: DB):
    if body.document_id:
        get_owned_document(db, user, body.document_id)
    source = {"manual": True}
    if body.word:
        same = select(Card).where(Card.owner_id == user.id, Card.document_id == body.document_id, func.lower(Card.front) == body.front.strip().lower())
        if (have := next((c for c in db.scalars(same) if (c.source or {}).get("kind") == "word"), None)) is not None:
            return {**card_out(have), "existing": True}
        source = {"kind": "word"}
    if body.document_id and body.chapter_index is not None:
        source |= {"chapter_index": body.chapter_index, "paragraph_index": body.paragraph_index}
    c = Card(owner_id=user.id, document_id=body.document_id, front=body.front.strip(), back=body.back.strip(), source=source)
    db.add(c)
    db.commit()
    return card_out(c)


@router.post("/from-highlights", status_code=201)
def from_highlights(body: FromDocIn, user: CurrentUser, db: DB):
    """One card per highlight (not already carded): the passage with its key term blanked out, answer = the term."""
    doc = get_owned_document(db, user, body.document_id)
    done = _existing_sources(db, user.id, "highlight_id")
    text = " ".join(c.prose for c in doc.chapters)
    phrases = nlp.key_phrases(text, 30)
    made = []
    for h in db.scalars(select(Highlight).where(Highlight.document_id == doc.id, Highlight.owner_id == user.id).order_by(Highlight.created_at)):
        if h.id in done or len(made) >= body.count:
            continue
        passage = " ".join(h.text.split())
        hit = srs.cloze(passage, phrases)
        front, back = (hit[0], hit[1]) if hit else (f"Recall this passage from “{doc.title}”", passage)
        c = Card(owner_id=user.id, document_id=doc.id, front=front, back=back, source={"highlight_id": h.id, "chapter_index": h.chapter_index})
        db.add(c)
        made.append(c)
    db.commit()
    return {"created": len(made), "cards": [card_out(c) for c in made]}


@router.post("/from-document", status_code=201)
def from_document(body: FromDocIn, user: CurrentUser, db: DB):
    """Term → definition cards drawn from the document's own text."""
    doc = get_owned_document(db, user, body.document_id)
    have = {c.front.lower() for c in db.scalars(select(Card).where(Card.owner_id == user.id, Card.document_id == doc.id))}
    cards = [c for c in nlp.flashcards(" ".join(ch.prose for ch in doc.chapters), limit=body.count * 2) if c["front"].lower() not in have][: body.count]
    made = [Card(owner_id=user.id, document_id=doc.id, front=c["front"], back=c["back"], source={"generated": True}) for c in cards]
    db.add_all(made)
    db.commit()
    return {"created": len(made), "cards": [card_out(c) for c in made]}


@router.get("/queue")
def queue(user: CurrentUser, db: DB, limit: int = Query(default=20, ge=1, le=100), document_id: str | None = None):
    now = utcnow()
    stmt = select(Card).where(Card.owner_id == user.id, Card.suspended.is_(False), Card.due_at <= now)
    if document_id:
        stmt = stmt.where(Card.document_id == document_id)
    due_total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    cards = db.scalars(stmt.order_by(Card.due_at).limit(limit)).all()
    return {"due": due_total, "cards": [card_out(c) for c in cards]}


@router.post("/cards/{card_id}/review")
def review(card_id: str, body: ReviewIn, user: CurrentUser, db: DB):
    c = get_owned(db, Card, user, card_id, "Card")
    now = utcnow()
    nxt, due = srs.schedule(srs.State(c.ease, c.interval_days, c.reps, c.lapses), body.grade, now)
    c.ease, c.interval_days, c.reps, c.lapses, c.due_at, c.last_reviewed_at = nxt.ease, nxt.interval_days, nxt.reps, nxt.lapses, due, now
    db.add(ReviewLog(owner_id=user.id, card_id=c.id, grade=body.grade, at=now))
    db.commit()
    return card_out(c)


@router.patch("/cards/{card_id}")
def update_card(card_id: str, body: CardPatch, user: CurrentUser, db: DB):
    c = get_owned(db, Card, user, card_id, "Card")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    db.commit()
    return card_out(c)


@router.delete("/cards/{card_id}", status_code=204)
def delete_card(card_id: str, user: CurrentUser, db: DB):
    db.delete(get_owned(db, Card, user, card_id, "Card"))
    db.commit()


@router.get("/stats")
def stats(user: CurrentUser, db: DB):
    now = utcnow()
    cards = db.scalars(select(Card).where(Card.owner_id == user.id)).all()
    active = [c for c in cards if not c.suspended]
    logs = db.scalars(select(ReviewLog).where(ReviewLog.owner_id == user.id, ReviewLog.at >= now - timedelta(days=60))).all()
    days = {aware(l.at).date() for l in logs}
    streak, day = 0, now.date()
    if day not in days:  # a streak is still alive until the day is over
        day -= timedelta(days=1)
    while day in days:
        streak += 1
        day -= timedelta(days=1)
    recent = [l for l in logs if aware(l.at) >= now - timedelta(days=30)]
    return {
        "total": len(cards), "due": sum(1 for c in active if aware(c.due_at) <= now), "new": sum(1 for c in active if c.reps == 0 and c.last_reviewed_at is None),
        "mature": sum(1 for c in active if c.interval_days >= srs.MATURE_DAYS), "reviewed_today": sum(1 for l in logs if aware(l.at).date() == now.date()),
        "streak_days": streak, "retention_30d": round(sum(1 for l in recent if l.grade != "again") / len(recent), 2) if recent else None,
    }


# ─── Study coach ──────────────────────────────────────────────────────────────
class PlanIn(BaseModel):
    title: str = Field(default="My exam", min_length=1, max_length=120)
    exam_date: date
    document_ids: list[str] = Field(min_length=1, max_length=12)
    minutes_per_day: int = Field(default=45, ge=10, le=480)


class TaskPatch(BaseModel):
    done: bool


class PracticeIn(BaseModel):
    """A quiz on one weak topic, on one book, or (nothing given) a test over the planned books, weak topics first."""

    document_id: str | None = None
    chapter_index: int | None = Field(default=None, ge=0)
    from_paragraph: int = Field(default=0, ge=0)
    to_paragraph: int = Field(default=0, ge=0)
    count: int = Field(default=6, ge=2, le=20)


# "Today" is the reader's own date: the server runs in UTC and cannot know it.
Today = Annotated[date, Query(description="The reader's local date")]


def _check_today(today: date) -> date:
    if abs((today - utcnow().date()).days) > 1:
        raise HTTPException(status_code=422, detail="Your device's date looks wrong. Check it and try again.")
    return today


@router.get("/coach")
def coach_view(user: CurrentUser, db: DB, today: Today):
    plan = db.get(StudyPlan, user.id)
    found = coach.topics(db, user.id)
    return {"plan": coach.today_view(db, plan, _check_today(today)) if plan else None, "weak": [t for t in found if t["weak"]][:12],
            "strong": sum(not t["weak"] for t in found), "answered": sum(t["answered"] for t in found)}


@router.put("/coach/plan")
def save_plan(body: PlanIn, user: CurrentUser, db: DB, today: Today):
    if body.exam_date <= _check_today(today):
        raise HTTPException(status_code=422, detail="Choose an exam date after today.")
    if (body.exam_date - today).days > 730:
        raise HTTPException(status_code=422, detail="Choose an exam date within two years.")
    ids = list(dict.fromkeys(body.document_ids))
    for i in ids:
        get_owned_document(db, user, i)
    plan = db.get(StudyPlan, user.id)
    if not plan:
        plan = StudyPlan(owner_id=user.id, days={})
        db.add(plan)
    plan.title, plan.exam_date, plan.document_ids, plan.minutes_per_day = body.title.strip() or "My exam", body.exam_date.isoformat(), ids, body.minutes_per_day
    db.flush()
    return coach.today_view(db, plan, today, rebuild=True)


@router.delete("/coach/plan", status_code=204)
def delete_plan(user: CurrentUser, db: DB):
    plan = db.get(StudyPlan, user.id)
    if plan:
        db.delete(plan)
        db.commit()


@router.patch("/coach/tasks/{task_id}")
def tick_task(task_id: str, body: TaskPatch, user: CurrentUser, db: DB, today: Today):
    plan = db.get(StudyPlan, user.id)
    key = _check_today(today).isoformat()
    tasks = ((plan.days or {}).get(key) or []) if plan else []
    if not any(t["id"] == task_id for t in tasks):
        raise HTTPException(status_code=404, detail="That task is not on today's list any more.")
    plan.days = {**plan.days, key: [{**t, "done": body.done} if t["id"] == task_id else t for t in tasks]}
    db.commit()
    return {"id": task_id, "done": body.done}


@router.post("/coach/practice", status_code=201)
def practice(body: PracticeIn, user: CurrentUser, db: DB):
    """Write a quiz about exactly the paragraphs that need work, and save it under Quizzes."""
    if body.document_id:
        doc = get_owned_document(db, user, body.document_id)
        text = coach.passage_text(db, doc.id, body.chapter_index, body.from_paragraph, max(body.from_paragraph, body.to_paragraph) + 1) if body.chapter_index is not None else None
        weak = []
    else:
        plan = db.get(StudyPlan, user.id)
        if not plan:
            raise HTTPException(status_code=422, detail="Set an exam date first.")
        weak = [t for t in coach.topics(db, user.id, plan.document_ids) if t["weak"]]
        doc = get_owned_document(db, user, weak[0]["document_id"] if weak else plan.document_ids[0])
        text = "\n\n".join(coach.passage_text(db, doc.id, t["chapter_index"], t["from_paragraph"], t["to_paragraph"] + 1) for t in weak if t["document_id"] == doc.id) or None
    made = quiz_service.generate(doc, None, body.count, passages=text)
    if len(made["questions"]) < min(3, body.count) and text:  # a few short paragraphs: widen to the chapter around them
        chapter = body.chapter_index if body.document_id else weak[0]["chapter_index"]
        made = quiz_service.generate(doc, chapter, body.count)
    if not made["questions"]:
        raise HTTPException(status_code=422, detail="That text is too short to build a quiz from.")
    q = Quiz(owner_id=user.id, document_id=doc.id, title=f"Practice · {doc.title}"[:200], questions=made["questions"], source={"kind": "ai", "engine": made["engine"], "practice": True})
    db.add(q)
    db.commit()
    return {"id": q.id, "title": q.title, "count": len(q.questions)}
