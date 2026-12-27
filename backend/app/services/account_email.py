"""Links sent by email that prove someone owns an address: resetting a password and confirming the address."""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import delete, or_, select

from ..config import get_settings
from ..database import SessionLocal
from ..models import EmailToken, User, aware, utcnow
from . import mailer

MINUTES = {"reset": 30, "verify": 24 * 60}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _issue(db, user: User, purpose: str) -> str:
    """A fresh link token. Earlier ones for the same purpose stop working."""
    now = utcnow()
    db.execute(delete(EmailToken).where(or_(EmailToken.expires_at < now, (EmailToken.user_id == user.id) & (EmailToken.purpose == purpose))))
    token = secrets.token_urlsafe(32)
    db.add(EmailToken(token_hash=_hash(token), user_id=user.id, purpose=purpose, email=user.email, expires_at=now + timedelta(minutes=MINUTES[purpose])))
    db.commit()
    return token


def _link(page: str, token: str) -> str:
    # after the "#" so that the token never reaches a server log or a referrer
    return f"{get_settings().app_url.rstrip('/')}/{page}#token={token}"


def peek(db, token: str, purpose: str) -> User | None:
    """The account a working link belongs to, without using the link up."""
    row = db.get(EmailToken, _hash(token))
    if row is None or row.purpose != purpose or aware(row.expires_at) < utcnow():
        return None
    user = db.get(User, row.user_id)
    return user if user and user.email == row.email else None


def spend(db, token: str) -> bool:
    """Use the link up. False when another request got there first. The caller commits."""
    return db.execute(delete(EmailToken).where(EmailToken.token_hash == _hash(token))).rowcount == 1


def send_reset(email: str) -> None:
    """Runs after the response, so neither its answer nor its timing tells whether the address has an account."""
    from ..seed import DEMO_EMAIL

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None or email == DEMO_EMAIL:
            return
        link = _link("reset-password", _issue(db, user, "reset"))
    mailer.send(email, "Reset your ReadVibe password", ["Someone asked to reset the password of your ReadVibe account. Choose a new one here:"],
                "Choose a new password", link, "The link works once, for 30 minutes. If this wasn’t you, ignore this email: your password stays as it is.")


def send_verification(user_id: str) -> None:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None or user.email_verified:
            return
        email, link = user.email, _link("verify-email", _issue(db, user, "verify"))
    mailer.send(email, "Confirm your email for ReadVibe", ["Please confirm that this address belongs to you, so that you can always get back into your account."],
                "Confirm my email", link, "The link works once, for 24 hours. If you didn’t sign up for ReadVibe, ignore this email.")
