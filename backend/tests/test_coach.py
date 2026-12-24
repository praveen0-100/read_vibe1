"""The study coach: mistakes find their paragraph, weak topics rise and heal, and the plan fits the days that are left."""
import uuid
from datetime import date, timedelta

import pytest

TODAY = date.today()
PARAS = {
    "volcano": "Volcanoes erupt when molten magma rises through cracks in the crust. Pressure from dissolved gas drives the magma upward until lava spills across the surface.",
    "glacier": "Glaciers are rivers of ice that creep downhill under their own weight. As they move they carve wide valleys and leave behind ridges of gravel called moraines.",
    "coral": "Coral reefs are built by tiny polyps that secrete limestone skeletons. Warm water makes the polyps expel their algae, which turns the reef white.",
    "desert": "Deserts receive less than twenty five centimetres of rain each year. Many desert plants store water in thick stems and open their pores only at night.",
}


@pytest.fixture()
def student(client):
    r = client.post("/api/auth/register", json={"name": "Coach", "email": f"coach-{uuid.uuid4().hex[:10]}@example.com", "password": "Str0ng-pass-phrase!"})
    assert r.status_code in (200, 201), r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _book(client, h, filler=12):
    pad = "This connecting paragraph talks about maps and travel in general terms so that every subject sits well apart from the next one. " * 6
    text = "\n\n".join(p for topic in PARAS.values() for p in [topic, *[f"{pad} Part {i}." for i in range(filler)]])
    r = client.post("/api/documents/upload", headers=h, files={"file": ("earth.txt", text.encode(), "text/plain")})
    assert r.status_code in (200, 201, 202), r.text
    return client.get("/api/documents", headers=h).json()[0]["id"]


def _quiz(client, h, doc):
    qs = [{"type": "multiple_choice", "question": "What drives magma upward in a volcano?", "options": ["Dissolved gas pressure", "Moonlight"], "correct": 0},
          {"type": "multiple_choice", "question": "What do glaciers leave behind as they carve valleys?", "options": ["Reefs", "Moraines of gravel"], "correct": 1}]
    return client.post("/api/quizzes", headers=h, json={"title": "Earth", "document_id": doc, "questions": qs}).json()


def _coach(client, h):
    r = client.get("/api/study/coach", headers=h, params={"today": TODAY.isoformat()})
    assert r.status_code == 200, r.text
    return r.json()


def _paragraph(client, h, doc, chapter, index):
    text = client.get(f"/api/documents/{doc}/chapters/{chapter}", headers=h).json()["content"]
    return [p for p in text.split("\n\n") if p.strip()][index]


def test_a_mistake_points_at_its_paragraph_and_heals(client, student):
    doc = _book(client, student)
    quiz = _quiz(client, student, doc)
    r = client.post(f"/api/quizzes/{quiz['id']}/attempts", headers=student, json={"score": 1, "total": 2, "answers": [{"id": 1, "choice": 1}, {"id": 2, "choice": 1}]}).json()
    assert [a["score"] for a in r["answers"]] == [0.0, 1.0]
    wrong = r["answers"][0]
    assert "magma" in _paragraph(client, student, doc, wrong["chapter_index"], wrong["paragraph_index"])

    weak = _coach(client, student)["weak"]
    assert len(weak) == 1 and "magma" in weak[0]["excerpt"] and weak[0]["questions"] == ["What drives magma upward in a volcano?"]
    for _ in range(2):
        client.post(f"/api/quizzes/{quiz['id']}/attempts", headers=student, json={"score": 1, "total": 1, "answers": [{"id": 1, "choice": 0}]})
    healed = _coach(client, student)
    assert healed["weak"] == [] and healed["strong"] == 2


def test_forgotten_cards_count_as_evidence(client, student):
    doc = _book(client, student)
    card = client.post("/api/study/cards", headers=student, json={"front": "What do coral polyps secrete?", "back": "Limestone skeletons", "document_id": doc}).json()
    client.post(f"/api/study/cards/{card['id']}/review", headers=student, json={"grade": "again"})
    weak = _coach(client, student)["weak"]
    assert len(weak) == 1 and "Coral" in weak[0]["excerpt"]


def _plan(client, h, doc, days, minutes=30):
    return client.put("/api/study/coach/plan", headers=h, params={"today": TODAY.isoformat()},
                      json={"title": "Earth science", "exam_date": (TODAY + timedelta(days=days)).isoformat(), "document_ids": [doc], "minutes_per_day": minutes})


def test_plan_covers_the_book_before_the_exam(client, student):
    doc = _book(client, student)
    plan = _plan(client, student, doc, 10).json()
    assert plan["days_left"] == 10 and plan["unplanned_minutes"] == 0 and len(plan["ahead"]) == 9
    everything = [plan["tasks"], *[d["tasks"] for d in plan["ahead"]]]
    reads = [t for d in everything for t in d if t["kind"] == "read"]
    assert reads[0]["paragraph_index"] == 0
    for a, b in zip(reads, reads[1:]):  # no gap and no overlap between one day's reading and the next
        assert (b["chapter_index"], b["paragraph_index"]) > (a["chapter_index"], a["to_paragraph"])
    assert everything[-1][-1]["kind"] == "test" and not any(t["kind"] == "read" for d in everything[-2:] for t in d)


def test_a_card_reviewed_today_is_not_planned_again_today(client, student):
    doc = _book(client, student)
    cards = [client.post("/api/study/cards", headers=student, json={"front": f, "back": "Answer", "document_id": doc}).json() for f in ("Coral?", "Lava?")]
    client.post(f"/api/study/cards/{cards[0]['id']}/review", headers=student, json={"grade": "good"})
    plan = _plan(client, student, doc, 5).json()
    assert [t["cards"] for t in plan["tasks"] if t["kind"] == "cards"] == [1]
    assert [t["cards"] for t in plan["ahead"][0]["tasks"] if t["kind"] == "cards"] == [1]


def test_plan_says_when_time_is_too_short(client, student):
    doc = _book(client, student, filler=60)
    plan = _plan(client, student, doc, 2, minutes=10).json()
    assert plan["unplanned_minutes"] > 0 and plan["suggested_minutes"] > 10


def test_todays_tasks_stay_put_and_can_be_ticked(client, student):
    doc = _book(client, student)
    plan = _plan(client, student, doc, 5).json()
    ids = [t["id"] for t in plan["tasks"]]
    assert client.patch(f"/api/study/coach/tasks/{ids[0]}", headers=student, params={"today": TODAY.isoformat()}, json={"done": True}).status_code == 200
    again = _coach(client, student)["plan"]
    assert [t["id"] for t in again["tasks"]] == ids and again["tasks"][0]["done"]
    assert client.patch("/api/study/coach/tasks/nope", headers=student, params={"today": TODAY.isoformat()}, json={"done": True}).status_code == 404


def test_bad_dates_and_other_peoples_books_are_refused(client, student, auth):
    doc = _book(client, student)
    assert _plan(client, student, doc, 0).status_code == 422
    assert _plan(client, auth, doc, 5).status_code == 404
    assert client.get("/api/study/coach", headers=student, params={"today": "2001-01-01"}).status_code == 200  # no plan: nothing depends on the date
    _plan(client, student, doc, 5)
    assert client.get("/api/study/coach", headers=student, params={"today": "2001-01-01"}).status_code == 422


def test_practice_is_about_the_weak_paragraphs(client, student):
    doc = _book(client, student)
    quiz = _quiz(client, student, doc)
    client.post(f"/api/quizzes/{quiz['id']}/attempts", headers=student, json={"score": 0, "total": 1, "answers": [{"id": 2, "choice": 0}]})
    t = _coach(client, student)["weak"][0]
    r = client.post("/api/study/coach/practice", headers=student, json={"document_id": doc, "chapter_index": t["chapter_index"], "from_paragraph": t["from_paragraph"], "to_paragraph": t["to_paragraph"], "count": 4})
    assert r.status_code == 201 and r.json()["count"] >= 2
    assert client.post("/api/study/coach/practice", headers=student, json={}).status_code == 422  # no plan yet


def test_deleting_the_book_removes_its_evidence(client, student):
    doc = _book(client, student)
    quiz = _quiz(client, student, doc)
    client.post(f"/api/quizzes/{quiz['id']}/attempts", headers=student, json={"score": 0, "total": 1, "answers": [{"id": 1, "choice": 1}]})
    _plan(client, student, doc, 5)
    assert client.delete(f"/api/documents/{doc}", headers=student).status_code in (200, 204)
    view = _coach(client, student)
    assert view["weak"] == [] and view["plan"]["reading_minutes"] == 0


def test_a_word_saved_while_reading_is_one_card_and_not_a_weak_topic(client, student):
    doc = _book(client, student)
    word = {"front": "magma", "back": "பாறைக்குழம்பு", "document_id": doc, "word": True, "chapter_index": 0, "paragraph_index": 0}
    first = client.post("/api/study/cards", headers=student, json=word)
    assert first.status_code == 201, first.text
    again = client.post("/api/study/cards", headers=student, json={**word, "front": " Magma "}).json()
    assert again["id"] == first.json()["id"] and again["existing"]
    client.post(f"/api/study/cards/{again['id']}/review", headers=student, json={"grade": "again"})
    assert not _coach(client, student)["weak"]
