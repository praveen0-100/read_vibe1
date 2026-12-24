"""Changes that waited on a device: stored once, in the right order, and never over a newer edit."""
import uuid

import pytest


@pytest.fixture(scope="module")
def reader(client):
    r = client.post("/api/auth/register", json={"name": "Offline", "email": f"off-{uuid.uuid4().hex[:8]}@example.com", "password": "Str0ng-pass-phrase!"})
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    text = "\n\n".join(f"Paragraph {i} talks about rivers, boats and the people who live beside the water." for i in range(40))
    client.post("/api/documents/text", headers=h, json={"title": "Rivers", "author": "A", "content": text})
    return h, client.get("/api/documents", headers=h).json()[0]["id"]


def test_the_same_creation_twice_is_one_item(client, reader):
    h, doc = reader
    for path, body in ((f"/api/documents/{doc}/highlights", {"chapter_index": 0, "text": "rivers, boats"}),
                       (f"/api/documents/{doc}/bookmarks", {"chapter_index": 0, "scroll_ratio": 0.2}), ("/api/notes", {"title": "Mine"})):
        body = {**body, "id": uuid.uuid4().hex, "age": 3600}
        first = client.post(path, headers=h, json=body)
        assert first.status_code == 201, first.text
        assert first.json()["id"] == body["id"]
        assert client.post(path, headers=h, json={**body, "age": 7200}).json() == first.json()
    assert len(client.get(f"/api/documents/{doc}/highlights", headers=h).json()) == 1


def test_an_id_of_someone_else_is_refused(client, reader, auth):
    h, _ = reader
    mine = client.post("/api/notes", headers=h, json={"title": "Private", "id": uuid.uuid4().hex}).json()
    r = client.post("/api/notes", headers=auth, json={"title": "x", "id": mine["id"]})
    assert r.status_code == 409 and "Private" not in r.text
    assert client.post("/api/notes", headers=h, json={"title": "x", "id": "nope"}).status_code == 422


def test_the_newest_edit_wins(client, reader):
    h, doc = reader
    hl = client.post(f"/api/documents/{doc}/highlights", headers=h, json={"chapter_index": 0, "text": "the water", "id": uuid.uuid4().hex, "age": 900}).json()
    url = f"/api/documents/highlights/{hl['id']}"
    assert client.patch(url, headers=h, json={"note": "offline, after it was made", "age": 600}).json()["note"] == "offline, after it was made"
    assert client.patch(url, headers=h, json={"note": "offline, later still", "age": 300}).json()["note"] == "offline, later still"
    assert client.patch(url, headers=h, json={"note": "now"}).json()["note"] == "now"
    assert client.patch(url, headers=h, json={"note": "too old", "age": 100}).json()["note"] == "now"


def test_a_note_edited_in_two_places_keeps_both_texts(client, reader):
    h, _ = reader
    note = client.post("/api/notes", headers=h, json={"title": "Plan", "content": "a", "id": uuid.uuid4().hex, "age": 900}).json()
    client.patch(f"/api/notes/{note['id']}", headers=h, json={"content": "from the laptop"})
    for _ in range(2):  # the same waiting change, sent again after a lost answer
        r = client.patch(f"/api/notes/{note['id']}", headers=h, json={"content": "from the phone", "age": 400})
        assert r.status_code == 200 and r.json()["content"] == "from the laptop"
    found = [n for n in client.get("/api/notes", headers=h).json() if n["title"].startswith("Plan")]
    assert sorted((n["title"], n["content"]) for n in found) == [("Plan", "from the laptop"), ("Plan (offline version)", "from the phone")]


def test_an_old_reading_position_does_not_pull_the_reader_back(client, reader):
    h, doc = reader
    url = f"/api/documents/{doc}/progress"
    client.put(url, headers=h, json={"chapter_index": 0, "scroll_ratio": 0.3, "age": 5000})
    client.post(f"/api/documents/{doc}/open", headers=h)  # opening the app again must not make the waiting position look old
    assert client.put(url, headers=h, json={"chapter_index": 0, "scroll_ratio": 0.5, "age": 60}).json()["progress"] == 50
    assert client.put(url, headers=h, json={"chapter_index": 0, "scroll_ratio": 0.8}).json()["progress"] == 80
    assert client.put(url, headers=h, json={"chapter_index": 0, "scroll_ratio": 0.4, "age": 30}).json()["progress"] == 80
    assert client.get(f"/api/documents/{doc}", headers=h).json()["scroll_ratio"] == 0.8
