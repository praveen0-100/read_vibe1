"""The study coach: what a reader keeps getting wrong, where the book explains it, and what to do each day until the exam.

Evidence is every answered quiz question and every flashcard review. Each is tied to the paragraph it is about, neighbouring
paragraphs form a topic, and a topic's strength is a recency-weighted average that starts at "unknown" (0.5):

    strength = (0.5 + sum(weight * score)) / (1 + sum(weight)),   weight halves every HALF_LIFE days

so one slip counts, repeated slips count more, and answering correctly later repairs it. Nothing here needs an AI model.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Card, Chapter, Document, Passage, Quiz, QuizAnswer, ReviewLog, StudyPlan, aware, new_id, utcnow
from . import library_search, nlp

HALF_LIFE = 14.0  # days
WINDOW = 120  # days of history that still count
WEAK = 0.6
NEAR = 2  # paragraphs this close belong to one topic
WORDS_PER_MINUTE = 200
CARD_MINUTES = 0.35
WEAK_MINUTES, QUIZ_MINUTES, TEST_MINUTES = 6, 8, 20
GRADE_SCORE = {"again": 0.0, "hard": 0.5, "good": 1.0, "easy": 1.0}


# ─── Evidence ─────────────────────────────────────────────────────────────────
def locate(db: Session, owner_id: str, document_id: str, text: str, chapter_index: int | None = None) -> tuple[int, int] | None:
    """The (chapter, paragraph) of the document that `text` is about."""
    hits, _ = library_search.search(db, owner_id, text, 1, document_ids=[document_id], chapter_index=chapter_index, translate_query=False)
    return (hits[0].chapter_index, hits[0].paragraph_index) if hits else None


def record_answers(db: Session, owner_id: str, quiz: Quiz, answers: list[dict]) -> list[dict]:
    """Mark the answers of one attempt against the stored quiz, remember them, and say where each question is explained."""
    questions = {q["id"]: q for q in quiz.questions or []}
    out = []
    for a in answers:
        q = questions.pop(a["id"], None)
        if not q:
            continue
        if q["type"] == "short_answer":
            if a.get("score") is None:
                continue
            score, right = float(a["score"]), q.get("answer", "")
        else:
            if a.get("choice") is None:
                continue
            score, right = float(a["choice"] == q["correct"]), q["options"][q["correct"]]
        about = " ".join(x for x in (q["question"], right if q["type"] != "true_false" else "", q.get("explanation", "")) if x)
        place = locate(db, owner_id, quiz.document_id, about) if quiz.document_id else None
        chapter, paragraph = place or (None, None)
        db.add(QuizAnswer(owner_id=owner_id, quiz_id=quiz.id, document_id=quiz.document_id, question=q["question"], score=score,
                          chapter_index=chapter, paragraph_index=paragraph))
        out.append({"id": q["id"], "score": score, "document_id": quiz.document_id, "chapter_index": chapter, "paragraph_index": paragraph})
    return out


def _evidence(db: Session, owner_id: str) -> list[tuple[str, int, int, float, float, str]]:
    """(document, chapter, paragraph, weight, score, what was asked), oldest first."""
    now = utcnow()
    since = now - timedelta(days=WINDOW)
    weight = lambda at: 0.5 ** ((now - aware(at)).total_seconds() / 86400 / HALF_LIFE)  # noqa: E731
    rows = [(a.document_id, a.chapter_index, a.paragraph_index, a.at, a.score, a.question) for a in db.scalars(
        select(QuizAnswer).where(QuizAnswer.owner_id == owner_id, QuizAnswer.at >= since, QuizAnswer.paragraph_index.is_not(None), QuizAnswer.document_id.is_not(None)))]
    for log, card in db.execute(select(ReviewLog, Card).join(Card, Card.id == ReviewLog.card_id).where(
            ReviewLog.owner_id == owner_id, ReviewLog.at >= since, Card.document_id.is_not(None))):
        source = card.source or {}
        if source.get("kind") == "word":  # knowing a word's translation says nothing about the topic
            continue
        if "paragraph_index" not in source:  # found once, then kept on the card
            place = locate(db, owner_id, card.document_id, f"{card.front} {card.back}", source.get("chapter_index"))
            card.source = source = {**source, "chapter_index": place[0] if place else source.get("chapter_index"), "paragraph_index": place[1] if place else None}
        if source.get("paragraph_index") is not None and source.get("chapter_index") is not None:
            rows.append((card.document_id, source["chapter_index"], source["paragraph_index"], log.at, GRADE_SCORE[log.grade], card.front))
    db.commit()
    rows.sort(key=lambda r: aware(r[3]))
    return [(d, c, p, weight(at), score, text) for d, c, p, at, score, text in rows]


def topics(db: Session, owner_id: str, document_ids: list[str] | None = None) -> list[dict]:
    """Every part of the books there is evidence about, weakest first, with its strength and the questions that went wrong."""
    grouped: dict[tuple[str, int], list] = defaultdict(list)
    for row in _evidence(db, owner_id):
        if document_ids is None or row[0] in document_ids:
            grouped[row[:2]].append(row)
    found = []
    for (doc_id, chapter), rows in grouped.items():
        rows.sort(key=lambda r: r[2])
        group: list = []
        for r in rows:
            if group and r[2] - group[-1][2] > NEAR:
                found.append((doc_id, chapter, group))
                group = []
            group.append(r)
        found.append((doc_id, chapter, group))
    ids = {f[0] for f in found}
    titles = dict(db.execute(select(Document.id, Document.title).where(Document.id.in_(ids))).all())
    chapters = {(d, p): t for d, p, t in db.execute(select(Chapter.document_id, Chapter.position, Chapter.title).where(Chapter.document_id.in_(ids)))}
    out = []
    for doc_id, chapter, rows in found:
        total = sum(r[3] for r in rows)
        strength = (0.5 + sum(r[3] * r[4] for r in rows)) / (1 + total)
        misses = [r for r in rows if r[4] < 0.6]
        paragraph = max(misses or rows, key=lambda r: r[3] * (1 - r[4]))[2]
        out.append({"id": f"{doc_id}:{chapter}:{rows[0][2]}", "document_id": doc_id, "document_title": titles.get(doc_id, ""), "chapter_index": chapter,
                    "chapter_title": chapters.get((doc_id, chapter), ""), "paragraph_index": paragraph, "from_paragraph": rows[0][2], "to_paragraph": rows[-1][2],
                    "strength": round(strength, 3), "weak": bool(misses) and strength < WEAK, "answered": len(rows), "missed": len(misses),
                    "questions": list(dict.fromkeys(r[5] for r in reversed(misses)))[:3]})
    out.sort(key=lambda t: (not t["weak"], t["strength"], -t["missed"]))
    for t in out:
        if t["weak"]:
            t["excerpt"] = passage_text(db, t["document_id"], t["chapter_index"], t["paragraph_index"], t["paragraph_index"])
            phrases = nlp.key_phrases(" ".join([*t["questions"], t["excerpt"]]), 1)
            t["label"] = phrases[0][:1].upper() + phrases[0][1:] if phrases else t["chapter_title"]
            t["excerpt"] = t["excerpt"][:240]
    return out


def passage_text(db: Session, document_id: str, chapter_index: int, first: int, last: int) -> str:
    """The passages of a chapter that cover paragraphs first..last."""
    rows = db.execute(select(Passage.paragraph_index, Passage.text).where(Passage.document_id == document_id, Passage.chapter_index == chapter_index)
                      .order_by(Passage.position)).all()
    starts = [p for p, _ in rows if p <= first]
    begin = max(starts) if starts else 0
    return "\n\n".join(text for p, text in rows if begin <= p <= last)


# ─── The plan ─────────────────────────────────────────────────────────────────
def _unread(db: Session, docs: list[Document]) -> list[dict]:
    """What is left to read, cut into passages with their reading time, from the place each book is open at."""
    out = []
    for doc in docs:
        if doc.progress >= 99.5:
            continue
        chapters = {p: (t, w) for p, t, w in db.execute(select(Chapter.position, Chapter.title, Chapter.word_count).where(Chapter.document_id == doc.id))}
        parts = defaultdict(list)
        for c, para, size in db.execute(select(Passage.chapter_index, Passage.paragraph_index, func.length(Passage.text))
                                        .where(Passage.document_id == doc.id, Passage.chapter_index >= doc.current_chapter).order_by(Passage.position)):
            parts[c].append((para, size))
        for c, rows in parts.items():
            title, words = chapters.get(c, ("", 0))
            size, seen = sum(s for _, s in rows) or 1, 0
            for para, s in rows:
                seen += s
                if c == doc.current_chapter and seen / size <= (doc.scroll_ratio or 0):
                    continue
                out.append({"document_id": doc.id, "document_title": doc.title, "chapter_index": c, "chapter_title": title, "paragraph_index": para,
                            "minutes": max(words, 1) * s / size / WORDS_PER_MINUTE})
    return out


def _take(units: list[dict], minutes: float) -> list[dict]:
    """Remove about `minutes` of reading from the front of `units`, as one task per chapter touched."""
    tasks: list[dict] = []
    left = minutes
    while units and left > 0.05:
        u = units.pop(0)
        left -= u["minutes"]
        if tasks and (tasks[-1]["document_id"], tasks[-1]["chapter_index"]) == (u["document_id"], u["chapter_index"]):
            tasks[-1]["minutes"] += u["minutes"]
            tasks[-1]["to_paragraph"] = u["paragraph_index"]
        else:
            tasks.append({"kind": "read", **u, "to_paragraph": u["paragraph_index"]})
        tasks[-1]["ends_chapter"] = not units or (units[0]["document_id"], units[0]["chapter_index"]) != (u["document_id"], u["chapter_index"])
    return tasks


def build(db: Session, plan: StudyPlan, today: date) -> tuple[list[list[dict]], dict]:
    """Tasks for every day from `today` to the day before the exam, and a summary of whether the time is enough.

    New reading fills the first four fifths of the days; the rest is for weak topics and a full practice test the day before."""
    exam = date.fromisoformat(plan.exam_date)
    count = max(1, (exam - today).days)
    docs = [d for d in db.scalars(select(Document).where(Document.owner_id == plan.owner_id, Document.id.in_(plan.document_ids or [])))]
    docs.sort(key=lambda d: plan.document_ids.index(d.id))
    library_search.ensure_indexed(db, plan.owner_id)
    units = _unread(db, docs)
    weak = [t for t in topics(db, plan.owner_id, [d.id for d in docs]) if t["weak"]]
    end = utcnow() + timedelta(hours=12)  # not a whole day: a card rated Good just now comes back in one day, and that is tomorrow's work
    due = [aware(x) for x in db.scalars(select(Card.due_at).where(Card.owner_id == plan.owner_id, Card.suspended.is_(False), Card.document_id.in_([d.id for d in docs])))]
    revision = max(1, round(count / 5)) if count >= 3 else 0
    reading_days = count - revision
    to_read = sum(u["minutes"] for u in units)
    days: list[list[dict]] = []
    for i in range(count):
        tasks: list[dict] = []
        cards = sum(1 for x in due if x <= end) if i == 0 else sum(1 for x in due if end + timedelta(days=i - 1) < x <= end + timedelta(days=i))
        if cards:
            tasks.append({"kind": "cards", "cards": cards, "minutes": cards * CARD_MINUTES})
        if weak and (i < len(weak) or i >= reading_days):
            t = weak[i % len(weak)]
            tasks.append({"kind": "weak", "minutes": WEAK_MINUTES, **{k: t[k] for k in ("document_id", "document_title", "chapter_index", "chapter_title", "paragraph_index", "from_paragraph", "to_paragraph", "label")}})
        last = i == count - 1 and count >= 2
        if docs and last:
            tasks.append({"kind": "test", "document_id": docs[0].id, "minutes": TEST_MINUTES})
        elif docs and i % 3 == 2:
            tasks.append({"kind": "quiz", "document_id": docs[(i // 3) % len(docs)].id, "document_title": docs[(i // 3) % len(docs)].title, "minutes": QUIZ_MINUTES})
        if units and i < reading_days:
            room = max(plan.minutes_per_day - sum(t["minutes"] for t in tasks), plan.minutes_per_day * 0.4)
            share = sum(u["minutes"] for u in units) / (reading_days - i)
            tasks += _take(units, min(share, room))
        for t in tasks:
            t.update(id=new_id()[:12], minutes=max(1, round(t["minutes"])), done=False)
        days.append(tasks)
    left = sum(u["minutes"] for u in units)
    summary = {"days_left": (exam - today).days, "reading_minutes": round(to_read), "unplanned_minutes": round(left), "weak": len(weak),
               "suggested_minutes": round(plan.minutes_per_day + left / max(1, reading_days) + 0.5) if left >= 1 else None}
    return days, summary


def _finished(db: Session, plan: StudyPlan, task: dict) -> bool:
    """Work that can be seen to be finished ticks itself off."""
    if task["kind"] == "cards":
        return not db.scalar(select(func.count(Card.id)).where(Card.owner_id == plan.owner_id, Card.suspended.is_(False),
                                                              Card.document_id.in_(plan.document_ids), Card.due_at <= utcnow()))
    if task["kind"] == "read":
        doc = db.get(Document, task["document_id"])
        return bool(doc) and (doc.current_chapter > task["chapter_index"] or doc.progress >= 99.5)
    return False


def today_view(db: Session, plan: StudyPlan, today: date, rebuild: bool = False) -> dict:
    """The plan as shown: today's fixed tasks, the days ahead as they look now, and the summary."""
    key = today.isoformat()
    over = today >= date.fromisoformat(plan.exam_date)
    days, summary = ([], {"days_left": (date.fromisoformat(plan.exam_date) - today).days}) if over else build(db, plan, today)
    saved = (plan.days or {}).get(key)
    if not over and (saved is None or rebuild):
        kept = [t for t in saved or [] if t["done"]]  # what is finished today stays on the list
        saved = kept + days[0]
        plan.days = {k: v for k, v in sorted({**(plan.days or {}), key: saved}.items())[-90:]}
    tasks = [{**t, "done": t["done"] or _finished(db, plan, t)} for t in saved or []]
    if saved and tasks != saved:
        plan.days = {**plan.days, key: tasks}
    db.commit()
    history = [{"date": k, "done": sum(t["done"] for t in v), "total": len(v)} for k, v in sorted((plan.days or {}).items()) if k < key][-7:]
    ahead = [{"date": (today + timedelta(days=i)).isoformat(), "minutes": sum(t["minutes"] for t in d), "tasks": d} for i, d in enumerate(days) if i][:14]
    return {"title": plan.title, "exam_date": plan.exam_date, "document_ids": plan.document_ids, "minutes_per_day": plan.minutes_per_day,
            "date": key, "tasks": tasks, "ahead": ahead, "history": history, **summary}
