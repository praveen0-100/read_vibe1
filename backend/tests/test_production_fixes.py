"""What used to break only on the live server: wiped disks, forgotten passwords, faked addresses, scans and interrupted jobs."""
import re
import shutil
import uuid
from datetime import timedelta

import pytest

from app.config import get_settings
from app.database import SessionLocal
from app.main import RateLimiter, rate_key
from app.models import Deck, Document, EmailToken, Job, User, utcnow
from app.services import audit, extraction, jobs, mailer, ocr, storage, throttle, transcribe

BOOK = ("Chapter 1\n\n" + "Rivers carry water and fine soil from the mountains to the sea every single day. " * 30).encode()


def person(client, email=None, password="correct horse battery"):
    email = email or f"p{uuid.uuid4().hex[:10]}@example.com"
    r = client.post("/api/auth/register", json={"name": "Pat", "email": email, "password": password})
    assert r.status_code == 201, r.text
    return email, {"Authorization": f"Bearer {r.json()['access_token']}"}, r.json()["user"]


# ── files ─────────────────────────────────────────────────────────────────────
@pytest.fixture()
def bucket(monkeypatch):
    moto = pytest.importorskip("moto")
    import boto3

    s = get_settings()
    for k, v in {"s3_endpoint_url": "https://s3.us-east-1.amazonaws.com", "s3_bucket": "books", "s3_access_key_id": "x", "s3_secret_access_key": "y", "s3_region": "us-east-1"}.items():
        monkeypatch.setattr(s, k, v)
    storage._s3.cache_clear()
    with moto.mock_aws():
        client = boto3.client("s3", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="y")
        client.create_bucket(Bucket="books")
        yield lambda: [o["Key"] for o in client.list_objects_v2(Bucket="books").get("Contents", [])]
    storage._s3.cache_clear()


def test_uploads_survive_a_wiped_disk_and_go_with_the_account(client, bucket):
    _, auth, user = person(client)
    doc = client.post("/api/documents/upload", headers=auth, files={"file": ("rivers.txt", BOOK)}).json()["document"]
    assert len(bucket()) == 1
    shutil.rmtree(get_settings().storage_dir / user["id"])  # what a restart does on Render
    r = client.get(f"/api/documents/{doc['id']}/file", headers=auth)
    assert r.status_code == 200 and r.content == BOOK
    client.post("/api/documents/upload", headers=auth, files={"file": ("second.txt", BOOK)})
    assert client.delete(f"/api/documents/{doc['id']}", headers=auth).status_code == 204
    assert len(bucket()) == 1
    assert client.post("/api/auth/me/delete", headers=auth, json={"password": "correct horse battery"}).status_code == 204
    assert bucket() == []


def test_an_upload_the_bucket_refuses_is_not_reported_as_saved(client, bucket, monkeypatch):
    _, auth, user = person(client)
    monkeypatch.setattr(get_settings(), "s3_bucket", "no-such-bucket")
    r = client.post("/api/documents/upload", headers=auth, files={"file": ("rivers.txt", BOOK)})
    assert r.status_code == 503 and "try again" in r.json()["detail"]
    assert client.get("/api/documents", headers=auth).json() == []
    assert not [p for p in (get_settings().storage_dir / user["id"]).rglob("*") if p.is_file()]


def test_a_file_lost_before_the_bucket_existed_says_so(client):
    _, auth, user = person(client)
    doc = client.post("/api/documents/upload", headers=auth, files={"file": ("rivers.txt", BOOK)}).json()["document"]
    shutil.rmtree(get_settings().storage_dir / user["id"])
    r = client.get(f"/api/documents/{doc['id']}/file", headers=auth)
    assert r.status_code == 404 and "still here to read" in r.json()["detail"]


# ── password reset and verification ───────────────────────────────────────────
@pytest.fixture()
def inbox(monkeypatch):
    sent = []
    throttle.reset_all()
    monkeypatch.setattr(mailer, "enabled", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, lines, button, link, footer: sent.append((to, link)) or True)
    yield sent
    throttle.reset_all()


def token(link):
    return re.search(r"#token=(.+)$", link)[1]


def test_forgotten_password_from_start_to_finish(client, inbox):
    email, auth, _ = person(client)
    inbox.clear()
    known = client.post("/api/auth/password/forgot", json={"email": email})
    unknown = client.post("/api/auth/password/forgot", json={"email": "nobody-here@example.com"})
    assert known.status_code == unknown.status_code == 202 and known.json() == unknown.json()
    assert [to for to, _ in inbox] == [email]
    link = inbox[0][1]
    assert "/reset-password#token=" in link
    assert client.post("/api/auth/password/reset", json={"token": token(link), "new_password": "short"}).status_code == 422
    r = client.post("/api/auth/password/reset", json={"token": token(link), "new_password": "a brand new secret 9"})
    assert r.status_code == 200 and r.json()["email"] == email
    assert client.post("/api/auth/password/reset", json={"token": token(link), "new_password": "yet another secret 9"}).status_code == 400
    assert client.get("/api/auth/me", headers=auth).status_code == 401  # every device was signed out
    assert client.post("/api/auth/login", json={"email": email, "password": "correct horse battery"}).status_code == 401
    r = client.post("/api/auth/login", json={"email": email, "password": "a brand new secret 9"})
    assert r.status_code == 200 and r.json()["user"]["email_verified"] is True


def test_only_the_newest_unexpired_link_works(client, inbox):
    email, _, user = person(client)
    inbox.clear()
    for _ in range(2):
        client.post("/api/auth/password/forgot", json={"email": email})
    old, new = (token(link) for _, link in inbox)
    assert client.post("/api/auth/password/reset", json={"token": old, "new_password": "a brand new secret 9"}).status_code == 400
    with SessionLocal() as db:
        row = db.query(EmailToken).filter_by(user_id=user["id"], purpose="reset").one()
        assert new not in row.token_hash  # only a hash is stored
        row.expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    assert client.post("/api/auth/password/reset", json={"token": new, "new_password": "a brand new secret 9"}).status_code == 400


def test_reset_emails_are_limited_and_the_demo_is_left_alone(client, demo, inbox):
    email, _, _ = person(client)
    inbox.clear()
    for _ in range(5):
        assert client.post("/api/auth/password/forgot", json={"email": email}).status_code == 202
    client.post("/api/auth/password/forgot", json={"email": "demo@readvibe.app"})
    assert len(inbox) == 3


def test_confirming_an_email(client, inbox):
    _, auth, _ = person(client)
    first = token(inbox[-1][1])
    assert client.get("/api/auth/me", headers=auth).json()["email_verified"] is False
    assert client.post("/api/auth/password/reset", json={"token": first, "new_password": "a brand new secret 9"}).status_code == 400  # wrong kind of link
    assert client.post("/api/auth/email/resend", headers=auth).status_code == 202
    assert client.post("/api/auth/email/verify", json={"token": first}).status_code == 400
    assert client.post("/api/auth/email/verify", json={"token": token(inbox[-1][1])}).status_code == 200
    assert client.get("/api/auth/me", headers=auth).json()["email_verified"] is True
    assert client.post("/api/auth/email/resend", headers=auth).status_code == 409


def test_a_link_stops_working_when_the_address_changes(client, inbox):
    _, auth, _ = person(client)
    link = token(inbox[-1][1])
    r = client.patch("/api/auth/me", headers=auth, json={"email": f"n{uuid.uuid4().hex[:8]}@example.com", "current_password": "correct horse battery"})
    assert r.status_code == 200, r.text
    assert client.post("/api/auth/email/verify", json={"token": link}).status_code == 400


def test_without_an_email_service_the_app_says_so(client):
    assert client.get("/api/auth/config").json()["email_enabled"] is False
    assert client.post("/api/auth/password/forgot", json={"email": "a@example.com"}).status_code == 503


def test_brevo_gets_the_message(monkeypatch):
    s, calls = get_settings(), []
    monkeypatch.setattr(s, "email_from", "hello@example.com")
    monkeypatch.setattr(s, "brevo_api_key", "k")

    class Reply:
        status_code, text = 201, ""

    monkeypatch.setattr(mailer.httpx, "post", lambda url, **kw: calls.append((url, kw)) or Reply)
    assert mailer.enabled() and mailer.send("a@example.com", "Hi", ["One <b>"], "Go", "https://x/#token=t", "Bye")
    url, kw = calls[0]
    assert url.endswith("/v3/smtp/email") and kw["headers"]["api-key"] == "k"
    assert kw["json"]["to"] == [{"email": "a@example.com"}] and "One &lt;b&gt;" in kw["json"]["htmlContent"]


# ── rate limit ────────────────────────────────────────────────────────────────
class Req:
    def __init__(self, headers=None, query=None, host="10.0.0.1"):
        self.headers, self.query_params, self.client = headers or {}, query or {}, type("C", (), {"host": host})


def test_made_up_tokens_and_addresses_share_one_allowance(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "client_ip_header", "cf-connecting-ip")
    keys = {rate_key(Req({"authorization": f"Bearer fake{i}", "x-forwarded-for": f"9.9.9.{i}", "cf-connecting-ip": "1.2.3.4"})) for i in range(20)}
    assert keys == {"ip:1.2.3.4"}
    assert audit.client_ip(Req({"x-forwarded-for": "9.9.9.9", "cf-connecting-ip": "1.2.3.4"})) == "1.2.3.4"
    _, auth, user = person(client)
    assert rate_key(Req({"authorization": auth["Authorization"]})) == f"user:{user['id']}"


def test_the_limiter_forgets_quiet_clients_and_stays_small(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.main.time.monotonic", lambda: now[0])
    lim = RateLimiter()
    lim.MAX_KEYS = 100
    for i in range(1000):
        lim.allow(f"k{i}", 5)
        assert len(lim.hits) <= 100
    assert [lim.allow("busy", 2)[0] for _ in range(3)] == [True, True, False]
    now[0] += 61
    assert lim.allow("busy", 2)[0] and list(lim.hits) == ["busy"]


# ── scanned PDFs ──────────────────────────────────────────────────────────────
WORDS = "The glaciers of the northern valley have been melting slowly for more than one hundred years and the river below them grows every spring"


def scan(pages):
    from io import BytesIO

    from PIL import Image, ImageDraw, ImageFont

    out = []
    for n in range(pages):
        im = Image.new("L", (1240, 700), 255)
        for i in range(0, 24, 6):
            ImageDraw.Draw(im).text((80, 80 + i * 14), " ".join(WORDS.split()[i:i + 6]), fill=0, font=ImageFont.load_default(44))
        out.append(im)
    buf = BytesIO()
    out[0].save(buf, "PDF", save_all=True, append_images=out[1:], resolution=150)
    return buf.getvalue()


def test_long_scans_stop_at_the_limit_and_say_so(monkeypatch):
    monkeypatch.setattr(get_settings(), "ocr_max_pages", 2)
    ocr.set_engine(lambda source, limit, langs: [WORDS, None][:limit])
    try:
        doc = extraction.extract("scan.pdf", scan(3))
    finally:
        ocr.set_engine(None)
    assert doc.ocr and doc.ocr_note == "Only the first 2 of 3 scanned pages were read. 1 page could not be read. "


@pytest.mark.skipif(not ocr._tesseract_ready(), reason="tesseract is not installed here")
def test_real_tesseract_reads_a_scan():
    assert "tam" in ocr._languages("eng+tam")
    doc = extraction.extract("scan.pdf", scan(1))
    assert doc.ocr and "glaciers" in " ".join(c.content for c in doc.chapters)


# ── interrupted jobs ──────────────────────────────────────────────────────────
def interrupt(job_id, model, ref):
    """Put a finished job back to how a killed server leaves it."""
    with SessionLocal() as db:
        db.get(Job, job_id).status = "processing"
        if ref:
            db.get(model, ref).status = "processing"
        db.commit()


def test_an_interrupted_import_finishes_after_a_restart(client):
    _, auth, _ = person(client)
    r = client.post("/api/documents/upload", headers=auth, files={"file": ("rivers.txt", BOOK)}).json()
    interrupt(r["job_id"], Document, r["document"]["id"])
    jobs.recover()
    assert client.get(f"/api/jobs/{r['job_id']}", headers=auth).json()["status"] == "completed"
    doc = client.get(f"/api/documents/{r['document']['id']}", headers=auth).json()
    assert doc["status"] == "ready" and len(doc["chapters"]) >= 1


def test_an_import_whose_file_is_gone_fails_clearly(client):
    _, auth, user = person(client)
    r = client.post("/api/documents/upload", headers=auth, files={"file": ("rivers.txt", BOOK)}).json()
    interrupt(r["job_id"], Document, r["document"]["id"])
    shutil.rmtree(get_settings().storage_dir / user["id"])
    jobs.recover()
    assert "upload it again" in client.get(f"/api/jobs/{r['job_id']}", headers=auth).json()["error"]
    assert client.get(f"/api/documents/{r['document']['id']}", headers=auth).json()["status"] == "failed"


def test_a_job_that_keeps_stopping_the_server_is_given_up(client, monkeypatch):
    _, auth, _ = person(client)
    r = client.post("/api/documents/upload", headers=auth, files={"file": ("rivers.txt", BOOK)}).json()
    monkeypatch.setattr(jobs, "submit", lambda *a: None)  # the server dies each time before finishing
    for _ in range(4):
        interrupt(r["job_id"], Document, r["document"]["id"])
        jobs.recover()
    job = client.get(f"/api/jobs/{r['job_id']}", headers=auth).json()
    assert job["status"] == "failed" and "several times" in job["error"] and job["retryable"]
    assert client.get(f"/api/documents/{r['document']['id']}", headers=auth).json()["status"] == "failed"


def test_a_failed_import_can_be_retried(client, monkeypatch):
    _, auth, _ = person(client)
    real = extraction.extract
    monkeypatch.setattr(extraction, "extract", lambda *a: (_ for _ in ()).throw(OSError("disk hiccup")))
    r = client.post("/api/documents/upload", headers=auth, files={"file": ("rivers.txt", BOOK)}).json()
    assert client.get(f"/api/documents/{r['document']['id']}", headers=auth).json()["status"] == "failed"
    monkeypatch.setattr(extraction, "extract", real)
    assert client.post(f"/api/jobs/{r['job_id']}/retry", headers=auth).json()["status"] == "completed"
    assert client.get(f"/api/documents/{r['document']['id']}", headers=auth).json()["status"] == "ready"


def test_a_deck_from_a_file_is_retried_from_the_kept_file(client, monkeypatch):
    from app.services import deck as deck_svc

    _, auth, user = person(client)
    folder = get_settings().storage_dir / user["id"]
    real = deck_svc.build
    monkeypatch.setattr(deck_svc, "build", lambda *a: (_ for _ in ()).throw(RuntimeError("no")))
    r = client.post("/api/decks/upload", headers=auth, files={"file": ("rivers.txt", BOOK)}, data={"slides": "6", "images": "false"}).json()
    assert [p for p in folder.rglob("*") if p.is_file()]
    interrupt(r["job_id"], Deck, r["deck"]["id"])
    monkeypatch.setattr(deck_svc, "build", real)
    jobs.recover()
    deck = client.get(f"/api/decks/{r['deck']['id']}", headers=auth).json()
    assert deck["status"] == "ready" and deck["slides"] and deck["meta"]["source"] == "upload:txt"
    assert not [p for p in folder.rglob("*") if p.is_file()]  # not kept once the slides exist


def test_a_transcription_resumes_and_old_recordings_are_swept(client, monkeypatch):
    _, auth, user = person(client)
    monkeypatch.setattr(transcribe, "configured", lambda: True)
    monkeypatch.setattr(transcribe, "transcribe", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("GPU busy")))
    folder = get_settings().storage_dir / user["id"]
    a, b = (client.post("/api/transcribe", headers=auth, files={"file": ("talk.wav", b"RIFFdata")}, data={"save": "false"}).json()["job_id"] for _ in range(2))
    assert len([p for p in folder.rglob("*") if p.is_file()]) == 2  # same name, two recordings
    monkeypatch.setattr(transcribe, "transcribe", lambda *x, **k: {"text": "hello", "turns": [], "words": [], "style": "readable"})
    interrupt(a, None, None)
    jobs.recover()
    assert client.get(f"/api/jobs/{a}", headers=auth).json()["result"]["text"] == "hello"
    with SessionLocal() as db:
        db.query(Job).filter_by(id=b).update({"updated_at": utcnow() - timedelta(days=8)})
        db.commit()
    jobs.recover()
    assert client.get(f"/api/jobs/{b}", headers=auth).json()["retryable"] is False
    assert not [p for p in folder.rglob("*") if p.is_file()]


def test_health_says_what_the_server_has(client):
    h = client.get("/api/health").json()
    assert (h["file_storage"], h["email"], h["ai_key"]) == ("disk", False, False)
