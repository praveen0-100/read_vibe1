"""Lists stay light (no chapter text / narration script) and broken audiobooks can be rebuilt instead of spinning forever."""
from app.database import SessionLocal
from app.models import Audiobook
from app.seed import FOCUSED_READING


def test_document_list_and_detail_describe_chapters(client, auth):
    doc = client.post("/api/documents/text", headers=auth, json={"title": "Light list", "content": FOCUSED_READING}).json()
    listed = next(d for d in client.get("/api/documents", headers=auth).json() if d["id"] == doc["id"])
    assert listed["chapter_count"] == doc["chapter_count"] > 0 and listed["chapters"] == []
    assert listed["current_chapter_title"] == doc["chapters"][0]["title"]
    detail = client.get(f"/api/documents/{doc['id']}", headers=auth).json()
    assert [c["title"] for c in detail["chapters"]] == [c["title"] for c in doc["chapters"]]
    ch = client.get(f"/api/documents/{doc['id']}/chapters/0", headers=auth).json()
    assert ch["total"] == doc["chapter_count"] and ch["content"]
    outline = client.get(f"/api/documents/{doc['id']}/outline", headers=auth).json()
    assert outline["total_chars"] > 0 and len(outline["items"]) == doc["chapter_count"]


def test_audiobook_list_uses_outline(client, auth):
    doc = client.post("/api/documents/text", headers=auth, json={"title": "Outline", "content": FOCUSED_READING}).json()
    book = client.post("/api/audio/audiobooks", headers=auth, json={"document_id": doc["id"], "tone": "Regular"}).json()["audiobook"]
    full = client.get(f"/api/audio/audiobooks/{book['id']}", headers=auth).json()
    listed = next(b for b in client.get("/api/audio/audiobooks", headers=auth).json() if b["id"] == book["id"])
    assert "script" not in listed
    assert [c["segments"] for c in listed["chapters"]] == [len(c["segments"]) for c in full["script"]]
    # rows saved before the outline column existed get it filled in on the next list
    with SessionLocal() as s:
        s.get(Audiobook, book["id"]).outline = None
        s.commit()
    again = next(b for b in client.get("/api/audio/audiobooks", headers=auth).json() if b["id"] == book["id"])
    assert again["chapters"] == listed["chapters"]
    with SessionLocal() as s:
        assert s.get(Audiobook, book["id"]).outline is not None


def test_failed_audiobook_can_be_rebuilt(client, auth):
    doc = client.post("/api/documents/text", headers=auth, json={"title": "Rebuild", "content": FOCUSED_READING}).json()
    book = client.post("/api/audio/audiobooks", headers=auth, json={"document_id": doc["id"], "tone": "Tough"}).json()["audiobook"]
    with SessionLocal() as s:  # what an interrupted generation used to leave behind
        b = s.get(Audiobook, book["id"])
        b.status, b.script, b.outline = "processing", [], []
        s.commit()
    from app.services import jobs
    jobs._fail_orphaned_audiobooks()
    stuck = client.get(f"/api/audio/audiobooks/{book['id']}", headers=auth).json()
    assert stuck["status"] == "failed" and stuck["error"]
    r = client.post(f"/api/audio/audiobooks/{book['id']}/regenerate", headers=auth)
    assert r.status_code == 202, r.text
    fixed = client.get(f"/api/audio/audiobooks/{book['id']}", headers=auth).json()
    assert fixed["status"] == "ready" and fixed["error"] is None and len(fixed["script"]) > 0
