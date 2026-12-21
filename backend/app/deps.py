"""Shared FastAPI dependencies."""
from typing import Annotated

from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .database import get_db
from .models import Document, User, UserSession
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


def get_owned(db: Session, model, user: User, obj_id: str, label: str = "Resource"):
    obj = db.get(model, obj_id)
    if not obj or getattr(obj, "owner_id", None) != user.id:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    return obj
