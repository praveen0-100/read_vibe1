"""Authentication and account management.

Sign-in yields a short-lived access token, a media token for <audio>/<img> URLs, and a rotating refresh token bound to a
server-side session (services/sessions.py). Sensitive actions (deleting the account, changing the email) ask for the password
again, and a second-factor code when two-step verification is on.
"""
import io
import json
import zipfile

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..config import get_settings
from ..deps import DB, CurrentUser
from ..models import Document, Highlight, Note, ResearchProject, User, UserSession, aware
from ..schemas import LoginIn, PasswordChange, PreferencesUpdate, ProfileUpdate, RegisterIn
from ..security import create_purpose_token, hash_password, needs_rehash, verify_password
from ..serializers import document_out, highlight_out, iso, note_out, research_out, user_out
from ..seed import DEMO_EMAIL, DEMO_PASSWORD
from ..services import account_email, audit, blocks, google_auth, mailer, passwords, sessions, storage, throttle

router = APIRouter(prefix="/auth", tags=["auth"])
NO_PASSWORD = "!"  # never matches verify_password()


def _agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


def _token_response(db, user: User, request: Request, method: str = "password") -> dict:
    """Start a session and return everything the client needs: access + media + refresh tokens and the user."""
    session, refresh = sessions.create(db, user, audit.client_ip(request), _agent(request), method)
    out = sessions.tokens_for(user, session)
    out.update(refresh_token=refresh, refresh_expires_at=iso(aware(session.expires_at)), user=user_out(user))
    return out


def _reject_weak(password: str, email: str, name: str) -> None:
    problems = passwords.check(password, email, name)
    if problems:
        raise HTTPException(status_code=422, detail=problems[0])


def note_failure(db, user: User, ip: str, agent: str | None, event: str = "login_failed") -> None:
    """Count a wrong password / code. Repeated failures lock the account, for longer each time, up to a day."""
    s = get_settings()
    user.failed_logins = (user.failed_logins or 0) + 1
    if user.failed_logins >= s.login_max_failures:
        user.failed_logins = 0
        minutes = throttle.lockout_minutes(s.login_lockout_minutes, user.lockout_level or 0)
        user.lockout_level = (user.lockout_level or 0) + 1
        user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    db.commit()
    audit.record(db, event, user.id, ip, agent)


def _locked_response(wait: int) -> HTTPException:
    mins = max(1, (wait + 59) // 60)
    return HTTPException(status_code=429, detail=f"Too many failed attempts. Try again in {mins} minute{'s' if mins != 1 else ''}.", headers={"Retry-After": str(wait)})


def _reauth(db, user: User, request: Request, password: str = "", code: str = "", confirm_email: str = "") -> None:
    """Prove it is really the account holder before something that cannot be undone. Wrong answers count toward lockout."""
    ip, agent = audit.client_ip(request), _agent(request)
    wait = throttle.blocked(f"reauth:{user.id}", 5, 900)
    if wait:
        raise _locked_response(wait)
    ok = True
    if user.password_hash != NO_PASSWORD:
        ok = verify_password(password, user.password_hash)
    else:  # Google-only account: no password exists, so the typed email stands in for it
        ok = confirm_email.strip().lower() == user.email
    if ok and user.totp_enabled:
        from .mfa import check_second_factor

        ok = bool(code) and check_second_factor(db, user, code) is not None
    if not ok:
        throttle.hit(f"reauth:{user.id}", 900)
        audit.record(db, "login_failed", user.id, ip, agent, step="reauth")
        needs = "password" if user.password_hash != NO_PASSWORD else "email address"
        raise HTTPException(status_code=403, detail=f"Confirm it’s you: your {needs}{' and a code from your authenticator app' if user.totp_enabled else ''} {'is' if not user.totp_enabled else 'are'} needed and didn’t match.")
    throttle.clear(f"reauth:{user.id}")


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(body: RegisterIn, request: Request, db: DB, background: BackgroundTasks):
    s = get_settings()
    ip = audit.client_ip(request)
    wait = throttle.blocked(f"reg:{ip}", s.register_ip_per_hour, 3600)
    if wait:
        raise _locked_response(wait)
    email = body.email.lower()
    _reject_weak(body.password, email, body.name)
    if db.scalar(select(User).where(User.email == email)):
        throttle.hit(f"reg:{ip}", 3600)
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    user = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password), preferences={}, email_verified=False,
                password_changed_at=datetime.now(timezone.utc))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # two submits raced past the check above
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with this email already exists") from None
    throttle.hit(f"reg:{ip}", 3600)
    if mailer.enabled():
        background.add_task(account_email.send_verification, user.id)
    return _token_response(db, user, request, "password")


_DUMMY_HASH = hash_password("timing-equaliser")  # verified when the email is unknown, so response time doesn't reveal which emails exist


@router.post("/login")
def login(body: LoginIn, request: Request, db: DB):
    s = get_settings()
    ip, agent = audit.client_ip(request), _agent(request)
    email = body.email.lower()
    wait = throttle.blocked(f"ip:{ip}", s.login_ip_failures, s.login_ip_window_seconds)
    if wait:
        audit.record(db, "login_throttled", None, ip, agent)
        raise _locked_response(wait)
    user = db.scalar(select(User).where(User.email == email))
    now = datetime.now(timezone.utc)
    if user and aware(user.locked_until) and aware(user.locked_until) > now:
        wait = int((aware(user.locked_until) - now).total_seconds()) + 1
        audit.record(db, "login_locked", user.id, ip, agent)
        raise _locked_response(wait)
    if not user:
        # unknown emails behave exactly like real ones: same timing, same lockout message after the same number of misses
        verify_password(body.password, _DUMMY_HASH)
        ghost = throttle.blocked(f"ghost:{email}", s.login_max_failures, s.login_lockout_minutes * 60)
        throttle.hit(f"ip:{ip}", s.login_ip_window_seconds)
        if ghost:
            raise _locked_response(ghost)
        throttle.hit(f"ghost:{email}", s.login_lockout_minutes * 60)
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    if not verify_password(body.password, user.password_hash):
        throttle.hit(f"ip:{ip}", s.login_ip_window_seconds)
        note_failure(db, user, ip, agent)
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    user.failed_logins, user.locked_until = 0, None
    if needs_rehash(user.password_hash):  # quietly move older hashes to the current algorithm
        user.password_hash = hash_password(body.password)
        audit.record(db, "password_upgraded", user.id, ip, agent)
    db.commit()
    if user.totp_enabled:
        # password was right, but the session only starts after the second factor
        return {"mfa_required": True, "mfa_token": create_purpose_token(user.id, "mfa", 5)}
    user.lockout_level = 0
    db.commit()
    audit.record(db, "login_success", user.id, ip, agent)
    return _token_response(db, user, request, "password")


def _require_email() -> None:
    if not mailer.enabled():
        raise HTTPException(status_code=503, detail="This server can’t send emails yet.")


class ForgotIn(BaseModel):
    email: EmailStr


@router.post("/password/forgot", status_code=202)
def forgot_password(body: ForgotIn, request: Request, db: DB, background: BackgroundTasks):
    """Email a reset link. The answer is the same whether or not the address has an account."""
    _require_email()
    ip, email = audit.client_ip(request), body.email.lower()
    if wait := throttle.blocked(f"forgot-ip:{ip}", 10, 3600):
        raise _locked_response(wait)
    throttle.hit(f"forgot-ip:{ip}", 3600)
    if not throttle.blocked(f"forgot:{email}", 3, 3600):  # nobody can fill someone else's inbox
        throttle.hit(f"forgot:{email}", 3600)
        audit.record(db, "password_reset_requested", db.scalar(select(User.id).where(User.email == email)), ip, _agent(request))
        background.add_task(account_email.send_reset, email)
    return {"detail": "If that address has an account, a reset link is on its way."}


_DEAD_LINK = "This link has expired or was already used. Ask for a new one."


class LinkIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class ResetIn(LinkIn):
    new_password: str = Field(max_length=128)


@router.post("/password/reset")
def reset_password(body: ResetIn, request: Request, db: DB):
    """Set a new password with an emailed link. Signs every device out; two-step verification stays on."""
    user = account_email.peek(db, body.token, "reset")
    if user is None:
        raise HTTPException(status_code=400, detail=_DEAD_LINK)
    _reject_weak(body.new_password, user.email, user.name)  # before the link is used up, so another password can be tried
    if not account_email.spend(db, body.token):
        db.rollback()
        raise HTTPException(status_code=400, detail=_DEAD_LINK)
    user.password_hash = hash_password(body.new_password)
    user.password_changed_at = datetime.now(timezone.utc)
    user.failed_logins, user.locked_until, user.lockout_level = 0, None, 0
    user.email_verified = True  # the link reached them, so the address is theirs
    db.commit()
    sessions.revoke_all(db, user.id, "password_reset")
    audit.record(db, "password_reset", user.id, audit.client_ip(request), _agent(request))
    return {"email": user.email}


@router.post("/email/verify")
def verify_email(body: LinkIn, request: Request, db: DB):
    user = account_email.peek(db, body.token, "verify")
    if user is None or not account_email.spend(db, body.token):
        db.rollback()
        raise HTTPException(status_code=400, detail=_DEAD_LINK)
    user.email_verified = True
    db.commit()
    audit.record(db, "email_verified", user.id, audit.client_ip(request), _agent(request))
    return {"email": user.email}


@router.post("/email/resend", status_code=202)
def resend_verification(user: CurrentUser, background: BackgroundTasks):
    _require_email()
    if user.email_verified:
        raise HTTPException(status_code=409, detail="Your email is already confirmed")
    if wait := throttle.blocked(f"verify:{user.id}", 3, 3600):
        raise HTTPException(status_code=429, detail="We’ve sent a few already. Check your spam folder, or try again later.", headers={"Retry-After": str(wait)})
    throttle.hit(f"verify:{user.id}", 3600)
    background.add_task(account_email.send_verification, user.id)
    return {"detail": f"Sent to {user.email}"}


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=400)


@router.post("/refresh")
def refresh(body: RefreshIn, request: Request, db: DB):
    """Trade the refresh token for a new access token and a new refresh token (the old one stops working)."""
    try:
        user, session, new_refresh = sessions.rotate(db, body.refresh_token, audit.client_ip(request), _agent(request))
    except sessions.SessionError:
        raise HTTPException(status_code=401, detail="Your session has ended. Please sign in again.") from None
    out = sessions.tokens_for(user, session)
    out.update(refresh_token=new_refresh, refresh_expires_at=iso(aware(session.expires_at)))
    return out


@router.post("/logout", status_code=204)
def logout(body: RefreshIn, request: Request, db: DB):
    """End this device's session. Takes the refresh token so it works even after the access token has expired."""
    sid, _, secret = body.refresh_token.partition(".")
    session = db.get(UserSession, sid) if len(sid) == 32 else None
    if session and session.revoked_at is None:
        digest = sessions._hash(secret)
        if digest in (session.refresh_hash, session.prev_refresh_hash):
            sessions.revoke(db, session, "logout")
            audit.record(db, "logout", session.user_id, audit.client_ip(request), _agent(request))


def _session_out(s: UserSession, current_id: str | None) -> dict:
    return {"id": s.id, "current": s.id == current_id, "device": sessions.describe_agent(s.agent), "ip": s.ip, "method": s.method,
            "created_at": iso(aware(s.created_at)), "last_used_at": iso(aware(s.last_used_at))}


@router.get("/sessions")
def list_sessions(request: Request, user: CurrentUser, db: DB):
    current = getattr(request.state, "session_id", None)
    return {"sessions": [_session_out(x, current) for x in sessions.listing(db, user.id)]}


@router.delete("/sessions/{session_id}", status_code=204)
def revoke_session(session_id: str, request: Request, user: CurrentUser, db: DB):
    target = db.get(UserSession, session_id)
    if not target or target.user_id != user.id:
        raise HTTPException(status_code=404, detail="Session not found")
    sessions.revoke(db, target, "user")
    audit.record(db, "session_revoked", user.id, audit.client_ip(request), _agent(request), session=session_id)


@router.post("/sessions/revoke-others")
def revoke_other_sessions(request: Request, user: CurrentUser, db: DB):
    n = sessions.revoke_all(db, user.id, "user", except_id=getattr(request.state, "session_id", None))
    audit.record(db, "sessions_revoked", user.id, audit.client_ip(request), _agent(request), count=n)
    return {"revoked": n}


@router.get("/config")
def auth_config():
    """Public: which sign-in methods the login page should offer, and the password rule it should explain."""
    return {"google_client_id": get_settings().google_client_id, "google_enabled": google_auth.enabled(), "email_enabled": mailer.enabled(),
            "password_min_length": get_settings().password_min_length}


class GoogleIn(BaseModel):
    credential: str = Field(min_length=20, max_length=8192)


@router.post("/google")
def google_login(body: GoogleIn, request: Request, db: DB):
    """Sign in (or sign up) with a Google Identity Services ID token."""
    ip, agent = audit.client_ip(request), _agent(request)
    wait = throttle.blocked(f"ip:{ip}", get_settings().login_ip_failures, get_settings().login_ip_window_seconds)
    if wait:
        raise _locked_response(wait)
    try:
        claims = google_auth.verify_credential(body.credential)
    except google_auth.GoogleAuthError as exc:
        throttle.hit(f"ip:{ip}", get_settings().login_ip_window_seconds)
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    sub, email = claims["sub"], claims["email"].lower()
    claimed = False
    user = db.scalar(select(User).where(User.google_sub == sub))
    if not user:
        # Link to an existing account with the same (Google-verified) email, else create one.
        user = db.scalar(select(User).where(User.email == email))
        if user:
            if not user.email_verified:
                # That account was created with this address but the address was never proven. Whoever made it may not be the
                # owner (anyone can sign up with someone else's email), so Google, which has proven it, takes the account over:
                # old password, two-step setup and every session are removed.
                claimed = True
                user.password_hash = NO_PASSWORD
                user.totp_enabled, user.totp_secret, user.backup_codes, user.totp_last_step = False, None, [], 0
                sessions.revoke_all(db, user.id, "account_claimed")
                audit.record(db, "account_claimed", user.id, ip, agent)
            user.google_sub = sub
        else:
            name = (claims.get("name") or email.split("@")[0]).strip()[:120]
            user = User(email=email, name=name, password_hash=NO_PASSWORD, preferences={}, google_sub=sub)
            db.add(user)
    user.email_verified = True
    if claims.get("picture"):
        user.avatar_url = claims["picture"][:500]
    db.commit()
    if user.totp_enabled:  # a Google sign-in must not walk around the account's second factor
        return {"mfa_required": True, "mfa_token": create_purpose_token(user.id, "mfa", 5)}
    audit.record(db, "google_login", user.id, ip, agent)
    out = _token_response(db, user, request, "google")
    out["account_claimed"] = claimed
    return out


@router.post("/demo")
def demo_login(request: Request, db: DB):
    """One-click access to the seeded demo workspace."""
    user = db.scalar(select(User).where(User.email == DEMO_EMAIL))
    if not user:
        from ..seed import seed_demo

        seed_demo(db)
        user = db.scalar(select(User).where(User.email == DEMO_EMAIL))
    if not user or not verify_password(DEMO_PASSWORD, user.password_hash):
        raise HTTPException(status_code=404, detail="Demo account is not available")
    return _token_response(db, user, request, "demo")


@router.get("/me")
def me(user: CurrentUser):
    return user_out(user)


@router.patch("/me")
def update_me(body: ProfileUpdate, request: Request, user: CurrentUser, db: DB, background: BackgroundTasks):
    if body.email and body.email.lower() != user.email:
        _reauth(db, user, request, body.current_password or "", body.code or "", user.email if user.password_hash == NO_PASSWORD else "")
        if db.scalar(select(User).where(User.email == body.email.lower())):
            raise HTTPException(status_code=409, detail="Email already in use")
        user.email = body.email.lower()
        user.email_verified = False  # the new address has not been proven yet
        sessions.revoke_all(db, user.id, "email_changed", except_id=getattr(request.state, "session_id", None))
        audit.record(db, "email_changed", user.id, audit.client_ip(request), _agent(request))
        if mailer.enabled():
            background.add_task(account_email.send_verification, user.id)
    if body.name:
        user.name = body.name.strip()
    db.commit()
    return user_out(user)


@router.put("/me/preferences")
def update_preferences(body: PreferencesUpdate, user: CurrentUser, db: DB):
    merged = dict(user.preferences or {})
    merged.update(body.preferences)
    user.preferences = merged
    db.commit()
    return user_out(user)


@router.post("/me/password")
def change_password(body: PasswordChange, request: Request, user: CurrentUser, db: DB):
    """Set a new password. Every other device is signed out: if the old password leaked, so did their sessions."""
    ip, agent = audit.client_ip(request), _agent(request)
    # Google-only accounts have no password yet and may set one without a current password.
    if user.password_hash != NO_PASSWORD:
        wait = throttle.blocked(f"pw:{user.id}", 5, 900)
        if wait:
            raise _locked_response(wait)
        if not verify_password(body.current_password, user.password_hash):
            throttle.hit(f"pw:{user.id}", 900)
            raise HTTPException(status_code=400, detail="Current password is incorrect")
        throttle.clear(f"pw:{user.id}")
        if body.new_password == body.current_password:
            raise HTTPException(status_code=422, detail="Choose a password you haven’t been using")
    _reject_weak(body.new_password, user.email, user.name)
    user.password_hash = hash_password(body.new_password)
    user.password_changed_at = datetime.now(timezone.utc)
    db.commit()
    others = sessions.revoke_all(db, user.id, "password_changed", except_id=getattr(request.state, "session_id", None))
    audit.record(db, "password_changed", user.id, ip, agent, signed_out_devices=others)
    return {"signed_out_other_devices": others}


@router.get("/me/export")
def export_data(user: CurrentUser, db: DB):
    """Download everything we store about the user (GDPR-style export)."""
    docs = db.scalars(select(Document).where(Document.owner_id == user.id)).all()
    payload = {
        "user": user_out(user),
        "documents": [document_out(d) for d in docs],
        "highlights": [highlight_out(h) for h in db.scalars(select(Highlight).where(Highlight.owner_id == user.id))],
        "notes": [note_out(n) for n in db.scalars(select(Note).where(Note.owner_id == user.id))],
        "research": [research_out(p) for p in db.scalars(select(ResearchProject).where(ResearchProject.owner_id == user.id))],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("readvibe-export.json", json.dumps(payload, indent=2))
        for d in docs:
            text = "\n\n".join(f"## {c.title}\n\n{blocks.markdown(c.content)}" for c in d.chapters)
            zf.writestr(f"documents/{storage.safe_name(d.title)}.md", f"# {d.title}\n\n{text}")
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="readvibe-export.zip"'})


class DeleteAccountIn(BaseModel):
    password: str = Field(default="", max_length=128)
    code: str = Field(default="", max_length=20)
    confirm_email: str = Field(default="", max_length=255)


@router.post("/me/delete", status_code=204)
def delete_account(body: DeleteAccountIn, request: Request, user: CurrentUser, db: DB):
    """Permanently delete the account. Needs the password (or the typed email for Google-only accounts) and a two-step code if on."""
    _reauth(db, user, request, body.password, body.code, body.confirm_email)
    storage.delete_owner(user.id)  # uploads, covers, recordings: everything, from the bucket too
    db.delete(user)
    db.commit()
