"""Shared FastAPI dependencies."""
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .database import get_db
from .models import Document, User, UserSession, aware, utcnow
from .security import decode_token
from .services import sessions

_bearer = HTTPBearer(auto_error=False)

DB = Annotated[Session, Depends(get_db)]


def get_current_user(
    request: Request,
    db: DB,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    token: Annotated[str | None, Query(include_in_schema=False)] = None,
) -> User:
    """A header carries a normal access token. A query-string token (for <audio>/<img>, which cannot send headers) must be a
    media token and is accepted for GET/HEAD only, so a URL that leaks from a log or referrer cannot change anything."""
    claims = None
    if credentials:
        claims = decode_token(credentials.credentials, "access")
    elif token and request.method in ("GET", "HEAD"):
        claims = decode_token(token, "media")
    user = session = None
    if claims:
        session = db.get(UserSession, claims[1])
        if sessions.is_active(session) and session.user_id == claims[0]:
            user = db.get(User, claims[0])
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    sessions.touch(db, session)
    request.state.user_id = user.id
    request.state.session_id = session.id
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_owned_document(db: Session, user: User, document_id: str) -> Document:
    doc = db.get(Document, document_id)
    if not doc or doc.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


def created_before(db: Session, model, user: User, obj_id: str | None):
    """The row a device already stored under the id it chose, when it sends the same change again. None = it is new."""
    obj = db.get(model, obj_id) if obj_id else None
    if obj is not None and obj.owner_id != user.id:
        raise HTTPException(status_code=409, detail="That id is already in use")
    return obj


def made_at(age: float | None) -> datetime | None:
    """When a change that waited on a device was made, from how many seconds ago the device says it was."""
    return None if age is None else utcnow() - timedelta(seconds=age)


def stamp(body) -> dict:
    """The id and the times of a new row whose creation may have waited on a device."""
    made = made_at(body.age)
    return {**({"id": body.id} if body.id else {}), **({"created_at": made, "updated_at": made} if made else {})}


def newer_than(row, made: datetime | None) -> bool:
    """True when `row` was edited after a waiting change was made, so the waiting change is out of date."""
    return made is not None and aware(row.updated_at) > made + timedelta(seconds=1)


def get_owned(db: Session, model, user: User, obj_id: str, label: str = "Resource"):
    obj = db.get(model, obj_id)
    if not obj or getattr(obj, "owner_id", None) != user.id:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    return obj
