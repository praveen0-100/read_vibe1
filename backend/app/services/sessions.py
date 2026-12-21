"""Server-side sessions: one row per signed-in device, a rotating refresh token, and instant revocation.

* The refresh token is `<session id>.<secret>`; only a SHA-256 of the secret is stored.
* Every refresh issues a new secret. The previous one is remembered, so presenting it again after the short grace window means
  a copy was stolen (or replayed): the whole session is revoked and the owner is told in their security log.
* Access tokens carry the session id, so revoking a session (sign-out, "sign out other devices", password change, theft) ends it
  immediately instead of waiting for a token to expire.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..config import get_settings
from ..models import User, UserSession, aware
from ..security import create_access_token, create_media_token
from . import audit


class SessionError(Exception):
    """The refresh token cannot be used; the client must sign in again."""


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _expiry(session: UserSession) -> datetime:
    return aware(session.expires_at)


def is_active(session: UserSession | None) -> bool:
    if not session or session.revoked_at is not None:
        return False
    now = _now()
    s = get_settings()
    if _expiry(session) <= now:
        return False
    return aware(session.last_used_at) + timedelta(days=s.session_idle_days) > now


def create(db, user: User, ip: str, agent: str | None, method: str) -> tuple[UserSession, str]:
    """Start a session; returns it with the (only ever shown once) refresh token."""
    s = get_settings()
    secret = secrets.token_urlsafe(48)
    session = UserSession(
        user_id=user.id, refresh_hash=_hash(secret), expires_at=_now() + timedelta(days=s.refresh_token_days),
        ip=(ip or "")[:64], agent=(agent or "")[:200], method=method,
    )
    db.add(session)
    db.flush()
    _prune(db, user.id, keep=session.id)
    db.commit()
    return session, f"{session.id}.{secret}"


def _prune(db, user_id: str, keep: str) -> None:
    """Cap live sessions per account: the oldest are signed out first (a stolen-and-forgotten device ages out)."""
    live = [x for x in db.scalars(select(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
                                   .order_by(UserSession.last_used_at.desc())) if is_active(x)]
    for old in live[get_settings().max_sessions_per_user:]:
        if old.id != keep:
            old.revoked_at, old.revoked_reason = _now(), "limit"


def tokens_for(user: User, session: UserSession) -> dict:
    access, expires = create_access_token(user.id, session.id)
    media, media_expires = create_media_token(user.id, session.id)
    return {"access_token": access, "token_type": "bearer", "expires_at": expires.isoformat(), "media_token": media,
            "media_expires_at": media_expires.isoformat(), "session_id": session.id}


def rotate(db, refresh_token: str, ip: str, agent: str | None) -> tuple[User, UserSession, str]:
    """Trade a refresh token for a new pair. Raises SessionError when it is unknown, expired, revoked or replayed."""
    sid, _, secret = (refresh_token or "").partition(".")
    if not re.fullmatch(r"[0-9a-f]{32}", sid) or len(secret) < 20 or len(secret) > 200:
        raise SessionError("invalid")
    session = db.get(UserSession, sid)
    if not session or session.revoked_at is not None:
        raise SessionError("revoked")
    presented = _hash(secret)
    now = _now()
    current = hmac.compare_digest(presented, session.refresh_hash)
    previous = bool(session.prev_refresh_hash) and hmac.compare_digest(presented, session.prev_refresh_hash)
    if not (current or previous):
        raise SessionError("invalid")
    if previous:
        # Either a response was lost on the way to the client (harmless, within the grace window) or an old copy is being replayed.
        if not session.rotated_at or (now - aware(session.rotated_at)).total_seconds() > get_settings().refresh_grace_seconds:
            revoke(db, session, "reuse_detected")
            audit.record(db, "session_reuse_detected", session.user_id, ip, agent, session=session.id)
            raise SessionError("reuse")
    if not is_active(session):
        raise SessionError("expired")
    user = db.get(User, session.user_id)
    if not user:
        raise SessionError("invalid")
    new_secret = secrets.token_urlsafe(48)
    session.prev_refresh_hash = session.refresh_hash
    session.refresh_hash = _hash(new_secret)
    session.rotated_at = session.last_used_at = now
    session.ip, session.agent = (ip or session.ip)[:64], (agent or session.agent)[:200]
    db.commit()
    return user, session, f"{session.id}.{new_secret}"


def revoke(db, session: UserSession, reason: str) -> None:
    if session.revoked_at is None:
        session.revoked_at, session.revoked_reason = _now(), reason
        db.commit()


def revoke_all(db, user_id: str, reason: str, except_id: str | None = None) -> int:
    n = 0
    for s in db.scalars(select(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))):
        if s.id != except_id:
            s.revoked_at, s.revoked_reason = _now(), reason
            n += 1
    db.commit()
    return n


def touch(db, session: UserSession) -> None:
    """Record activity at most once a minute so reading a page does not write to the database every time."""
    if (_now() - aware(session.last_used_at)).total_seconds() > 60:
        session.last_used_at = _now()
        db.commit()


def listing(db, user_id: str) -> list[UserSession]:
    rows = db.scalars(select(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
                      .order_by(UserSession.last_used_at.desc())).all()
    return [s for s in rows if is_active(s)]


def describe_agent(agent: str | None) -> str:
    """'Chrome on Windows' from a User-Agent string, for the device list."""
    a = agent or ""
    browser = next((n for p, n in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari")) if p in a), None)
    system = next((n for p, n in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Mac OS X", "macOS"),
                                  ("Linux", "Linux")) if p in a), None)
    if browser and system:
        return f"{browser} on {system}"
    return browser or system or ("Unknown device" if not a else a[:40])
