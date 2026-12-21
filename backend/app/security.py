"""Password hashing and signed tokens.

Passwords: Argon2id (memory-hard) for new hashes. Where argon2-cffi is unavailable, scrypt from the standard library is used instead.
Older PBKDF2 hashes still verify, and `needs_rehash` lets the sign-in upgrade them the next time the right password is typed.

Tokens (all HS256 JWTs signed with READVIBE_JWT_SECRET):
* access  - 15 minutes, carries the session id (`sid`) so a revoked session stops working at once.
* media   - hours, GET-only, for <audio>/<img> URLs that cannot send headers. Never accepted in a header or for writes.
* purpose - a few minutes, valid for one step only (finishing a two-factor sign-in).
The long-lived credential is the opaque refresh token in services/sessions.py, never a JWT.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import threading
from datetime import datetime, timedelta, timezone

import jwt

from .config import get_settings

ISSUER = "readvibe"
LEEWAY = 30  # seconds of clock skew tolerated between the API and a client or host

try:  # pragma: no cover - exercised implicitly by whichever backend is installed
    from argon2 import PasswordHasher
    from argon2 import exceptions as _argon_exc

    _ARGON = PasswordHasher(time_cost=2, memory_cost=47104, parallelism=1)  # 46 MiB, the OWASP-recommended floor for Argon2id
except ImportError:  # pragma: no cover
    _ARGON = None

_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**15, 8, 1
_LEGACY_ITERATIONS = 390_000
# Hashing is memory-hard on purpose, so only a few run at once: a burst of sign-in attempts queues instead of exhausting the host.
_slots = threading.BoundedSemaphore(4)


def hash_password(password: str) -> str:
    with _slots:
        if _ARGON is not None:
            return _ARGON.hash(password)
        salt = os.urandom(16)
        digest = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, maxmem=2**27, dklen=32)
        return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    if not stored or stored == "!":
        return False
    with _slots:
        try:
            if stored.startswith("$argon2"):
                if _ARGON is None:
                    return False
                try:
                    return _ARGON.verify(stored, password)
                except (_argon_exc.VerifyMismatchError, _argon_exc.VerificationError, _argon_exc.InvalidHashError):
                    return False
            parts = stored.split("$")
            if parts[0] == "scrypt" and len(parts) == 6:
                _, n, r, p, salt_b64, digest_b64 = parts
                digest = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), n=int(n), r=int(r), p=int(p), maxmem=2**27, dklen=32)
                return hmac.compare_digest(digest, base64.b64decode(digest_b64))
            if parts[0] == "pbkdf2_sha256" and len(parts) == 4:
                _, iterations, salt_b64, digest_b64 = parts
                digest = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iterations))
                return hmac.compare_digest(digest, base64.b64decode(digest_b64))
        except (ValueError, TypeError):
            return False
    return False


def needs_rehash(stored: str) -> bool:
    """True when the stored hash is weaker than what new passwords get (old PBKDF2, or older Argon2 parameters)."""
    if not stored or stored == "!":
        return False
    if _ARGON is not None:
        return not stored.startswith("$argon2") or _ARGON.check_needs_rehash(stored)
    return not stored.startswith("scrypt$")


# ─── JWTs ─────────────────────────────────────────────────────────────────────
def _encode(payload: dict) -> str:
    s = get_settings()
    return jwt.encode({"iss": ISSUER, **payload}, s.jwt_secret, algorithm=s.jwt_algorithm)


def _decode(token: str) -> dict | None:
    s = get_settings()
    try:
        return jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm], issuer=ISSUER, leeway=LEEWAY,
                          options={"require": ["exp", "iat", "sub", "iss"]})
    except jwt.PyJWTError:
        return None


def create_access_token(user_id: str, session_id: str) -> tuple[str, datetime]:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=get_settings().access_token_minutes)
    return _encode({"sub": user_id, "sid": session_id, "type": "access", "iat": now, "exp": expires}), expires


def create_media_token(user_id: str, session_id: str) -> tuple[str, datetime]:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=get_settings().media_token_minutes)
    return _encode({"sub": user_id, "sid": session_id, "type": "media", "iat": now, "exp": expires}), expires


def decode_token(token: str, kind: str = "access") -> tuple[str, str] | None:
    """(user_id, session_id) for a valid token of the given kind, else None."""
    payload = _decode(token)
    if not payload or payload.get("type") != kind or not payload.get("sid"):
        return None
    return payload["sub"], payload["sid"]


def create_purpose_token(user_id: str, purpose: str, minutes: int = 5) -> str:
    """A short-lived token that is valid for ONE purpose only (e.g. finishing a two-factor sign-in): never a session."""
    now = datetime.now(timezone.utc)
    return _encode({"sub": user_id, "type": purpose, "iat": now, "exp": now + timedelta(minutes=minutes)})


def decode_purpose_token(token: str, purpose: str) -> str | None:
    payload = _decode(token)
    return payload.get("sub") if payload and payload.get("type") == purpose else None
