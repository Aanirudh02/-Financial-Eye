"""Shared request dependencies: the database session, the signed-in user and today's date."""

from datetime import date
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import read_access_token
from app.db.session import SessionLocal, get_db
from app.ml.runner import SessionFactory
from app.models import User

DbSession = Annotated[Session, Depends(get_db)]

_bearer = HTTPBearer(auto_error=False)

WRITER_ROLES = frozenset({"admin", "analyst"})


def get_current_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    user_id = read_access_token(credentials.credentials) if credentials else None
    user = db.get(User, user_id) if user_id is not None else None
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not signed in or session expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_writer(user: CurrentUser) -> User:
    """Analysts and admins may change data; viewers may only read."""
    if user.role not in WRITER_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Read-only account")
    return user


Writer = Annotated[User, Depends(require_writer)]


def today() -> date:
    """The date overdue and ageing are measured against; tests override it."""
    return date.today()


Today = Annotated[date, Depends(today)]


def session_factory() -> SessionFactory:
    """Sessions for work that outlives the request (detection runs); tests override it."""
    return SessionLocal


Sessions = Annotated[SessionFactory, Depends(session_factory)]
