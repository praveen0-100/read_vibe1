"""Security audit trail: who did what, from where, when. Written for sign-in, lockouts, 2FA and password changes.

Entries hold no secrets (never passwords, codes or tokens). Users can read their own trail; it is the first thing to look at
after "was that me?".
"""
from __future__ import annotations

from ..models import AuditEvent
from . import metrics

EVENTS = {"login_success", "login_failed", "login_locked", "login_throttled", "mfa_failed", "mfa_enabled", "mfa_disabled", "backup_code_used", "password_changed",
          "google_login", "logout", "session_revoked", "sessions_revoked", "session_reuse_detected", "account_claimed", "email_changed", "password_upgraded",
          "password_reset_requested", "password_reset", "email_verified"}


def record(db, event: str, user_id: str | None, ip: str | None = None, agent: str | None = None, **detail) -> None:
    db.add(AuditEvent(owner_id=user_id, event=event, ip=(ip or "")[:64], agent=(agent or "")[:200], detail=detail or {}))
    db.commit()
    metrics.incr(f"auth_{event}")


def client_ip(request) -> str:
    """The caller's address. READVIBE_CLIENT_IP_HEADER, when set, names a header the host's edge controls. X-Forwarded-For is client-controlled except for what OUR proxies append, so with
    READVIBE_TRUSTED_PROXY_HOPS=N the Nth entry from the right is used; 0 keeps the legacy first-entry behaviour."""
    from ..config import get_settings

    header = get_settings().client_ip_header
    if header and (edge := request.headers.get(header, "").strip()):
        return edge[:64]
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        parts = [p.strip() for p in fwd.split(",") if p.strip()]
        hops = get_settings().trusted_proxy_hops
        if parts:
            return (parts[-hops] if 0 < hops <= len(parts) else parts[0])[:64]
    return (request.client.host if request.client else "") or ""
