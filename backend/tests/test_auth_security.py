"""Sign-in hardening: password policy and hashing, rotating refresh sessions, revocation, lockout and step-up checks."""
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.config import get_settings
from app.database import SessionLocal
from app.models import User, UserSession
from app.security import hash_password, needs_rehash, verify_password
from app.services import passwords, throttle

PW = "correct horse battery"


def _register(client, email, pw=PW, name="Sec Tester"):
    r = client.post("/api/auth/register", json={"name": name, "email": email, "password": pw})
    assert r.status_code == 201, r.text
    return r.json()


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


# ─── passwords ────────────────────────────────────────────────────────────────
def test_password_policy_rejects_weak_choices(client):
    for bad in ("short1", "password123", "qwertyuiop", "aaaaaaaaaaaa", "abcdefghijkl", "1234567890"):
        r = client.post("/api/auth/register", json={"name": "W", "email": f"w{abs(hash(bad))}@example.com", "password": bad})
        assert r.status_code == 422, bad
        assert isinstance(r.json()["detail"], str) and r.json()["detail"]
    r = client.post("/api/auth/register", json={"name": "W", "email": "gardener.joe@example.com", "password": "gardener.joe2024"})
    assert r.status_code == 422 and "email" in r.json()["detail"].lower()
    assert passwords.problems("a long passphrase of random words") == []


def test_new_hashes_are_memory_hard_and_old_ones_upgrade(client):
    h = hash_password(PW)
    assert h.startswith("$argon2") or h.startswith("scrypt$")
    assert verify_password(PW, h) and not verify_password("nope", h) and not needs_rehash(h)
    # a PBKDF2 hash from the old system still verifies, is flagged, and is replaced on the next successful sign-in
    import base64, hashlib, os

    salt = os.urandom(16)
    legacy = "pbkdf2_sha256$390000$%s$%s" % (base64.b64encode(salt).decode(), base64.b64encode(hashlib.pbkdf2_hmac("sha256", PW.encode(), salt, 390000)).decode())
    assert verify_password(PW, legacy) and needs_rehash(legacy)
    _register(client, "legacy@example.com")
    with SessionLocal() as db:
        u = db.query(User).filter_by(email="legacy@example.com").one()
        u.password_hash = legacy
        db.commit()
    assert client.post("/api/auth/login", json={"email": "legacy@example.com", "password": PW}).status_code == 200
    with SessionLocal() as db:
        assert not needs_rehash(db.query(User).filter_by(email="legacy@example.com").one().password_hash)
    assert client.post("/api/auth/login", json={"email": "legacy@example.com", "password": PW}).status_code == 200


# ─── tokens and sessions ──────────────────────────────────────────────────────
def test_sign_in_issues_access_media_and_refresh_tokens(client):
    out = _register(client, "tokens@example.com")
    assert {"access_token", "refresh_token", "media_token", "session_id", "expires_at"} <= set(out)
    assert client.get("/api/auth/me", headers=_bearer(out["access_token"])).status_code == 200
    exp = jwt.decode(out["access_token"], options={"verify_signature": False})
    assert exp["exp"] - exp["iat"] <= 15 * 60 + 5  # short-lived


def test_access_token_expiry_and_tampering(client):
    out = _register(client, "expiry@example.com")
    s = get_settings()
    claims = jwt.decode(out["access_token"], options={"verify_signature": False})
    now = datetime.now(timezone.utc)
    expired = jwt.encode({**claims, "iat": now - timedelta(hours=2), "exp": now - timedelta(hours=1)}, s.jwt_secret, algorithm="HS256")
    assert client.get("/api/auth/me", headers=_bearer(expired)).status_code == 401
    forged = jwt.encode(claims, "another-secret-another-secret-123", algorithm="HS256")
    assert client.get("/api/auth/me", headers=_bearer(forged)).status_code == 401
    no_alg = jwt.encode(claims, key=None, algorithm="none")
    assert client.get("/api/auth/me", headers=_bearer(no_alg)).status_code == 401
    # a token with no session id (the old format) is not accepted
    legacy = jwt.encode({k: v for k, v in claims.items() if k != "sid"}, s.jwt_secret, algorithm="HS256")
    assert client.get("/api/auth/me", headers=_bearer(legacy)).status_code == 401


def test_media_token_is_get_only_and_never_a_bearer(client):
    out = _register(client, "media@example.com")
    assert client.get(f"/api/auth/me?token={out['media_token']}").status_code == 200
    assert client.post(f"/api/auth/me/preferences?token={out['media_token']}", json={"preferences": {}}).status_code in (401, 405)
    assert client.put(f"/api/auth/me/preferences?token={out['media_token']}", json={"preferences": {"x": 1}}).status_code == 401
    assert client.get("/api/auth/me", headers=_bearer(out["media_token"])).status_code == 401  # wrong kind in a header
    assert client.get(f"/api/auth/me?token={out['access_token']}").status_code == 401  # access tokens are not for URLs


def test_refresh_rotates_and_detects_reuse(client, monkeypatch):
    out = _register(client, "rotate@example.com")
    r1 = client.post("/api/auth/refresh", json={"refresh_token": out["refresh_token"]})
    assert r1.status_code == 200, r1.text
    new = r1.json()
    assert new["refresh_token"] != out["refresh_token"]
    assert client.get("/api/auth/me", headers=_bearer(new["access_token"])).status_code == 200
    # replaying the old token right away is a retried request (lost response): allowed inside the grace window
    replay = client.post("/api/auth/refresh", json={"refresh_token": out["refresh_token"]})
    assert replay.status_code == 200
    new = replay.json()  # the replay rotated again, so this is now the current token
    # outside the window the same replay means the token was copied: the whole session is ended
    monkeypatch.setattr(get_settings(), "refresh_grace_seconds", -1)
    latest = client.post("/api/auth/refresh", json={"refresh_token": new["refresh_token"]}).json()
    assert client.post("/api/auth/refresh", json={"refresh_token": new["refresh_token"]}).status_code == 401  # the stale copy
    assert client.post("/api/auth/refresh", json={"refresh_token": latest["refresh_token"]}).status_code == 401
    assert client.get("/api/auth/me", headers=_bearer(latest["access_token"])).status_code == 401
    events = [e["event"] for e in client.get("/api/auth/security", headers=_bearer(_login(client, "rotate@example.com")["access_token"])).json()["events"]]
    assert "session_reuse_detected" in events


def _login(client, email, pw=PW):
    r = client.post("/api/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return r.json()


def test_refresh_rejects_garbage_and_expired(client):
    assert client.post("/api/auth/refresh", json={"refresh_token": "x" * 40}).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": "a" * 32 + "." + "b" * 40}).status_code == 401
    out = _register(client, "stale@example.com")
    with SessionLocal() as db:
        s = db.get(UserSession, out["session_id"])
        s.last_used_at = datetime.now(timezone.utc) - timedelta(days=get_settings().session_idle_days + 1)
        db.commit()
    assert client.post("/api/auth/refresh", json={"refresh_token": out["refresh_token"]}).status_code == 401
    assert client.get("/api/auth/me", headers=_bearer(out["access_token"])).status_code == 401


def test_logout_ends_only_that_device(client):
    a = _register(client, "logout@example.com")
    b = _login(client, "logout@example.com")
    assert client.post("/api/auth/logout", json={"refresh_token": a["refresh_token"]}).status_code == 204
    assert client.get("/api/auth/me", headers=_bearer(a["access_token"])).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": a["refresh_token"]}).status_code == 401
    assert client.get("/api/auth/me", headers=_bearer(b["access_token"])).status_code == 200
    # someone else's refresh token (guessed secret) cannot sign a device out
    assert client.post("/api/auth/logout", json={"refresh_token": b["session_id"] + "." + "z" * 40}).status_code == 204
    assert client.get("/api/auth/me", headers=_bearer(b["access_token"])).status_code == 200


def test_session_list_and_revoke(client):
    a = _register(client, "devices@example.com")
    b = _login(client, "devices@example.com")
    c = _login(client, "devices@example.com")
    h = _bearer(a["access_token"])
    rows = client.get("/api/auth/sessions", headers=h).json()["sessions"]
    assert len(rows) == 3 and [r["id"] for r in rows if r["current"]] == [a["session_id"]]
    assert "refresh" not in str(rows).lower()
    assert client.delete(f"/api/auth/sessions/{b['session_id']}", headers=h).status_code == 204
    assert client.get("/api/auth/me", headers=_bearer(b["access_token"])).status_code == 401
    r = client.post("/api/auth/sessions/revoke-others", headers=h)
    assert r.json()["revoked"] == 1
    assert client.get("/api/auth/me", headers=_bearer(c["access_token"])).status_code == 401
    assert client.get("/api/auth/me", headers=h).status_code == 200
    # one account cannot touch another's sessions
    other = _register(client, "devices2@example.com")
    assert client.delete(f"/api/auth/sessions/{other['session_id']}", headers=h).status_code == 404


def test_password_change_signs_out_other_devices(client):
    a = _register(client, "changepw@example.com")
    b = _login(client, "changepw@example.com")
    h = _bearer(a["access_token"])
    assert client.post("/api/auth/me/password", headers=h, json={"current_password": "wrong", "new_password": "another long phrase 1"}).status_code == 400
    assert client.post("/api/auth/me/password", headers=h, json={"current_password": PW, "new_password": "password123"}).status_code == 422
    r = client.post("/api/auth/me/password", headers=h, json={"current_password": PW, "new_password": "another long phrase 1"})
    assert r.status_code == 200 and r.json()["signed_out_other_devices"] == 1
    assert client.get("/api/auth/me", headers=_bearer(b["access_token"])).status_code == 401
    assert client.get("/api/auth/me", headers=h).status_code == 200


def test_sessions_are_capped_per_account(client):
    first = _register(client, "cap@example.com")
    for _ in range(get_settings().max_sessions_per_user + 1):
        last = _login(client, "cap@example.com")
    assert client.get("/api/auth/me", headers=_bearer(first["access_token"])).status_code == 401  # oldest dropped
    assert client.get("/api/auth/me", headers=_bearer(last["access_token"])).status_code == 200


# ─── brute force ──────────────────────────────────────────────────────────────
def test_lockout_grows_and_hides_which_emails_exist(client):
    _register(client, "locked@example.com")
    s = get_settings()
    for _ in range(s.login_max_failures):
        assert client.post("/api/auth/login", json={"email": "locked@example.com", "password": "wrong one"}).status_code == 401
    r = client.post("/api/auth/login", json={"email": "locked@example.com", "password": PW})  # even the right password waits
    assert r.status_code == 429 and "Retry-After" in r.headers
    with SessionLocal() as db:
        u = db.query(User).filter_by(email="locked@example.com").one()
        assert u.lockout_level == 1
        first = (u.locked_until - datetime.now(timezone.utc).replace(tzinfo=u.locked_until.tzinfo)).total_seconds()
        u.locked_until = None
        db.commit()
    for _ in range(s.login_max_failures):
        client.post("/api/auth/login", json={"email": "locked@example.com", "password": "wrong one"})
    with SessionLocal() as db:
        u = db.query(User).filter_by(email="locked@example.com").one()
        second = (u.locked_until - datetime.now(timezone.utc).replace(tzinfo=u.locked_until.tzinfo)).total_seconds()
    assert second > first * 1.5  # each repeat locks for longer
    # an email that does not exist answers the same way, after the same number of tries
    codes = [client.post("/api/auth/login", json={"email": "ghost@example.com", "password": "whatever 123"}).status_code for _ in range(s.login_max_failures + 1)]
    assert codes == [401] * s.login_max_failures + [429]


def test_ip_throttle_pauses_a_noisy_address(client, monkeypatch):
    _register(client, "noisy@example.com")
    monkeypatch.setattr(get_settings(), "login_ip_failures", 4)
    throttle.reset_all()
    for i in range(4):
        assert client.post("/api/auth/login", json={"email": f"nobody{i}@example.com", "password": "wrong 12345"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "noisy@example.com", "password": PW}).status_code == 429
    throttle.reset_all()
    assert client.post("/api/auth/login", json={"email": "noisy@example.com", "password": PW}).status_code == 200


# ─── step-up ──────────────────────────────────────────────────────────────────
def test_email_change_and_delete_need_the_password(client):
    out = _register(client, "stepup@example.com")
    h = _bearer(out["access_token"])
    assert client.patch("/api/auth/me", headers=h, json={"email": "moved@example.com"}).status_code == 403
    assert client.patch("/api/auth/me", headers=h, json={"email": "moved@example.com", "current_password": "wrong"}).status_code == 403
    assert client.patch("/api/auth/me", headers=h, json={"name": "New Name"}).status_code == 200  # no re-check for harmless edits
    assert client.post("/api/auth/me/delete", headers=h, json={}).status_code == 403
    r = client.patch("/api/auth/me", headers=h, json={"email": "moved@example.com", "current_password": PW})
    assert r.status_code == 200 and r.json()["email"] == "moved@example.com"
    assert client.post("/api/auth/me/delete", headers=h, json={"password": PW}).status_code == 204
    assert client.post("/api/auth/login", json={"email": "moved@example.com", "password": PW}).status_code == 401


def test_two_step_code_is_required_for_destructive_actions(client):
    from app.services import totp

    out = _register(client, "twofa@example.com")
    h = _bearer(out["access_token"])
    setup = client.post("/api/auth/2fa/setup", headers=h).json()
    secret = setup["secret"]
    assert client.post("/api/auth/2fa/enable", headers=h, json={"code": totp.code_at(secret, totp.current_step())}).status_code == 200
    # enabling two-step signs out other devices; this one stays
    assert client.get("/api/auth/me", headers=h).status_code == 200
    assert client.post("/api/auth/me/delete", headers=h, json={"password": PW}).status_code == 403  # password alone is not enough
    assert client.post("/api/auth/me/delete", headers=h, json={"password": PW, "code": "000000"}).status_code == 403


def test_google_cannot_walk_around_two_step(client, monkeypatch):
    from app.services import google_auth, totp

    out = _register(client, "gtwofa@example.com")
    h = _bearer(out["access_token"])
    secret = client.post("/api/auth/2fa/setup", headers=h).json()["secret"]
    client.post("/api/auth/2fa/enable", headers=h, json={"code": totp.code_at(secret, totp.current_step())})
    # Google claims the unverified address: the squatter's password, 2FA and sessions are all gone, so a clean sign-in follows
    monkeypatch.setattr(get_settings(), "google_client_id", "test-client.apps.googleusercontent.com")
    monkeypatch.setattr(google_auth, "verify_credential", lambda c: {"sub": "g-2fa", "email": "gtwofa@example.com", "email_verified": True, "name": "Owner"})
    r = client.post("/api/auth/google", json={"credential": "c" * 40})
    assert r.status_code == 200 and r.json()["account_claimed"] and "mfa_required" not in r.json()
    assert client.get("/api/auth/me", headers=h).status_code == 401
    # once verified, turning two-step on is respected by Google sign-in too
    h2 = _bearer(r.json()["access_token"])
    secret = client.post("/api/auth/2fa/setup", headers=h2).json()["secret"]
    assert client.post("/api/auth/2fa/enable", headers=h2, json={"code": totp.code_at(secret, totp.current_step())}).status_code == 200
    again = client.post("/api/auth/google", json={"credential": "c" * 40}).json()
    assert again.get("mfa_required") is True and "access_token" not in again
