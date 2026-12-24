"""Library-wide search: indexing, ranking by wording and meaning, isolation between readers, cited answers and streaming."""
import json

import httpx
import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Document, Passage, aware
from app.services import blocks, library_answer, library_search, llm, translate


def events(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return [json.loads(line[5:]) for line in response.text.split("\n") if line.startswith("data:")]


def add(client, auth, title, content):
    r = client.post("/api/documents/text", headers=auth, json={"title": title, "author": "A", "content": content, "doc_type": "BOOK", "tags": ["t"]})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.fixture(scope="module")
def reader(client):
    r = client.post("/api/auth/register", json={"name": "Lib Reader", "email": "lib@example.com", "password": "supersecret1"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def books(client, reader):
    space = add(client, reader, "Space Notes", "# Planets\n\nJupiter is the largest planet in the solar system and has many moons orbiting around it.\n\n"
                "# Travel\n\nAstronauts lose bone density in orbit because their skeleton no longer carries their body weight.")
    cook = add(client, reader, "Kitchen Book", "# Bread\n\nKneading dough develops gluten, which traps gas and lets the loaf rise in the oven.\n\n"
               "# Soup\n\nSimmer the stock gently for two hours and skim the foam from the surface before serving it warm.")
    return {"space": space, "cook": cook}


def test_index_points_back_to_the_exact_paragraph(client, reader, books):
    r = client.get("/api/library/search", headers=reader, params={"q": "Why do astronauts lose bone density?"}).json()
    top = r["results"][0]
    assert top["document_id"] == books["space"] and top["n"] == 1
    chapter = client.get(f"/api/documents/{books['space']}/chapters/{top['chapter_index']}", headers=reader).json()
    assert chapter["content"].split("\n\n")[top["paragraph_index"]][:30] == top["text"][:30]


def test_finds_by_meaning_without_a_shared_word(client, reader, books):
    q = "baking yeast pastry flour"
    assert client.get("/api/library/search", headers=reader, params={"q": q, "method": "keyword"}).json()["results"] == []
    top = client.get("/api/library/search", headers=reader, params={"q": q}).json()["results"][0]
    assert top["document_id"] == books["cook"] and top["wording"] == 0 and top["meaning"] > 0.38


def test_other_readers_books_are_never_searched(client, auth, reader, books):
    r = client.get("/api/library/search", headers=auth, params={"q": "astronauts bone density orbit"}).json()
    assert all(x["document_id"] not in books.values() for x in r["results"])
    assert client.get("/api/library/search", headers=auth, params={"q": "bone", "document_id": books["space"]}).status_code == 404
    assert client.post("/api/library/ask", headers=auth, json={"question": "bone density?", "document_ids": [books["space"]]}).status_code == 404


def test_wildcards_in_a_query_are_plain_characters(client, reader, books):
    assert client.get("/api/library/search", headers=reader, params={"q": "100%_ \\ '\"", "method": "keyword"}).json()["results"] == []


def test_tamil_and_english_find_each_other(client, reader, books, monkeypatch):
    tamil = add(client, reader, "தமிழ் நூல்", "# அத்தியாயம் 1\n\nகடல் நீர் உப்பாக இருக்கும் காரணம் ஆறுகள் கொண்டு வரும் கனிமங்கள் ஆகும்.")
    known = {("salt in the sea", "ta"): "கடல் நீர் உப்பாக", ("எலும்பு அடர்த்தி", "en"): "bone density"}
    monkeypatch.setattr(translate, "translate_one", lambda t, target, source="en": known[(t, target)])
    assert client.get("/api/library/search", headers=reader, params={"q": "salt in the sea"}).json()["results"][0]["document_id"] == tamil
    assert client.get("/api/library/search", headers=reader, params={"q": "எலும்பு அடர்த்தி"}).json()["results"][0]["document_id"] == books["space"]

    def down(*_a, **_k):
        raise translate.TranslateError("no")
    monkeypatch.setattr(translate, "translate_one", down)
    r = client.get("/api/library/search", headers=reader, params={"q": "bone density"}).json()
    assert r["results"][0]["document_id"] == books["space"] and "Tamil" in r["notes"][0]  # says what it could not search
    client.delete(f"/api/documents/{tamil}", headers=reader)


def test_old_books_are_indexed_on_first_search_and_removed_with_the_book(client, reader):
    doc_id = add(client, reader, "Old", "# One\n\nThe lighthouse keeper polished the enormous lens every single evening before dusk arrived.")
    with SessionLocal() as db:
        db.query(Passage).filter(Passage.document_id == doc_id).delete()
        doc = db.get(Document, doc_id)
        doc.index_version = None
        db.commit()
        before = aware(doc.updated_at)
    r = client.get("/api/library/search", headers=reader, params={"q": "lighthouse keeper lens"}).json()
    assert r["results"][0]["document_id"] == doc_id
    with SessionLocal() as db:
        assert aware(db.get(Document, doc_id).updated_at) == before
    client.delete(f"/api/documents/{doc_id}", headers=reader)
    with SessionLocal() as db:
        assert db.scalars(select(Passage).where(Passage.document_id == doc_id)).all() == []


def test_long_paragraphs_are_cut_and_keep_their_paragraph_number():
    long = " ".join(f"Sentence number {i} talks about a different small thing." for i in range(80))
    parts = library_search.split_chapter(f"Short opening line here.\n\n{long}\n\nThe end.")
    assert all(len(t.split()) <= library_search.MAX_WORDS for _, t in parts)
    assert {i for i, _ in parts} <= {0, 1, 2} and len(parts) > 4


def test_ask_without_a_model_quotes_the_book_and_cites_it(client, reader, books):
    ev = events(client.post("/api/library/ask", headers=reader, json={"question": "Why does kneading dough matter?"}))
    assert [e["type"] for e in ev] == ["sources", "done"]
    done, sources = ev[-1], ev[0]["sources"]
    assert "gluten" in done["answer"] and done["engine"] == "local" and done["cited"]
    assert sources[done["cited"][0] - 1]["document_id"] == books["cook"]


def test_ask_about_something_absent_says_so(client, reader, books):
    ev = events(client.post("/api/library/ask", headers=reader, json={"question": "zxqv blorptang?"}))
    assert ev[-1]["found"] is False and ev[0]["sources"] == []


def test_ask_streams_and_drops_invented_citations(client, reader, books, monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)

    def fake(system, messages, max_tokens=0):
        assert "[1]" in messages[-1]["content"]
        yield "delta", "Half"
        yield "reset", ""
        yield "delta", "Gluten traps gas [1]. "
        yield "delta", "Made up [42]."
    monkeypatch.setattr(llm, "stream_text", fake)
    ev = events(client.post("/api/library/ask", headers=reader, json={"question": "Why knead dough?"}))
    assert [e["type"] for e in ev] == ["sources", "delta", "reset", "delta", "delta", "done"]
    assert ev[-1]["answer"] == "Gluten traps gas [1]. Made up." and ev[-1]["cited"] == [1]


def test_check_citations_handles_grouped_marks():
    assert library_answer.check_citations("A [1, 3]. B [9].", 3) == ("A [1][3]. B.", [1, 3])
    assert library_answer.check_citations("A 【2】. B 【1†L4-L9】.", 3) == ("A [2]. B [1].", [2, 1])


def test_agent_chat_streams_the_same_result(client, reader, books):
    ev = events(client.post("/api/agent/chat/stream", headers=reader, json={"message": "What does kneading do?", "document_id": books["cook"]}))
    assert ev[-1]["type"] == "done" and "gluten" in ev[-1]["reply"]
    assert client.post("/api/agent/chat/stream", headers=reader, json={"message": "hi", "document_id": "nope"}).status_code == 404


def test_hidden_thinking_never_reaches_the_reader():
    v = llm.VisibleText()
    assert "".join(v.feed(c) for c in ["Hi <th", "ink>secret</", "think> there", " a < b"]) + v.end() == "Hi  there a < b"


def _provider(monkeypatch, *names):
    monkeypatch.setattr(llm, "_providers", lambda: [llm.Provider(n, f"https://{n}.test/x", "m") for n in names])
    llm._down_until.clear()


def test_stream_moves_to_the_next_provider_when_one_breaks_off(monkeypatch):
    _provider(monkeypatch, "one", "two")

    def handler(request):
        if "one" in request.url.host:
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"Par"}}]}\n\ndata: {"error":{"message":"boom"}}\n\n')
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"Full"}}]}\n\ndata: [DONE]\n\n')
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(httpx, "stream", lambda method, url, **kw: httpx.Client(transport=transport).stream(method, url, json=kw["json"], headers=kw["headers"]))
    assert list(llm.stream_text("s", [{"role": "user", "content": "q"}])) == [("delta", "Par"), ("reset", ""), ("delta", "Full")]


def test_stream_raises_when_every_provider_fails(monkeypatch):
    _provider(monkeypatch, "one")
    transport = httpx.MockTransport(lambda r: httpx.Response(429, text="slow down"))
    monkeypatch.setattr(httpx, "stream", lambda method, url, **kw: httpx.Client(transport=transport).stream(method, url, json=kw["json"], headers=kw["headers"]))
    with pytest.raises(llm.LLMUnavailable):
        list(llm.stream_text("s", [{"role": "user", "content": "q"}]))
    llm._down_until.clear()


def test_gateway_streams_text_and_tool_calls(monkeypatch):
    from app.services.agent import gateway

    lines = [{"choices": [{"delta": {"content": "Let me "}}]}, {"choices": [{"delta": {"content": "look."}}]},
             {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "search_document", "arguments": '{"que'}}]}}]},
             {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'ry": "x"}'}}]}}]}]
    body = "".join(f"data: {json.dumps(x)}\n\n" for x in lines) + "data: [DONE]\n\n"
    transport = httpx.MockTransport(lambda r: httpx.Response(200, text=body))
    monkeypatch.setattr(httpx, "stream", lambda method, url, **kw: httpx.Client(transport=transport).stream(method, url, json=kw["json"], headers=kw["headers"]))
    monkeypatch.setattr(gateway, "chain", lambda: [gateway.Model("custom", "openai", "https://m.test/x", "m", None, True, 5)])
    got = []
    turn = gateway.converse("s", [{"role": "user", "content": "q"}], [{"name": "search_document", "description": "", "input_schema": {}}], on_delta=got.append)
    assert "".join(got) == "Let me look." and turn.tool_calls[0].args == {"query": "x"}


def test_blocks_round_trip():
    t = blocks.table([["Name", "a|b"], ["x\\", "2"], ["", ""]])
    assert blocks.kind(t) == "table" and blocks.table_rows(t) == [["Name", "a|b"], ["x\\", "2"]]
    assert blocks.table([["only one"], ["column"]]) is None
    img = blocks.image("a" * 32, "Fig [1] cell")
    assert blocks.kind(img) == "image" and blocks.plain(img) == "Fig 1 cell" and blocks.spoken(img).startswith("Picture:")
    assert blocks.kind(blocks.equation(r"\frac{a}{b}")) == "equation"
    assert blocks.prose(f"One.\n\n{t}\n\n{img}\n\nTwo.") == "One.\n\nTwo."


def test_search_as_you_type_matches_an_unfinished_word(client, reader, books):
    r = client.get("/api/search", headers=reader, params={"q": "astronau"}).json()
    assert r["passages"][0]["document_id"] == books["space"] and "Astronauts" in r["passages"][0]["snippet"]
    assert r["passages"][0]["paragraph_index"] == 0
