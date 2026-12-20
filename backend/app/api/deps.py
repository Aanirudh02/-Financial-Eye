"""Shared request dependencies: the database session, the signed-in user, the company the request
works in, and today's date.

Company-scoped routes depend on `CompanyScope` (any member) or `CompanyWriter` (admin or analyst).
The company comes from the `X-Company-Id` header. A company that does not exist and one the user
is not a member of both answer 404, so ids of other companies cannot be discovered.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.client import LLMClient, get_llm
from app.core.ratelimit import new_throttle
from app.core.security import read_access_token
from app.db.session import SessionLocal, get_db, scope_session
from app.ml.runner import SessionFactory
from app.models import Company, CompanyMember, User

DbSession = Annotated[Session, Depends(get_db)]

_bearer = HTTPBearer(auto_error=False)

WRITER_ROLES = frozenset({"admin", "analyst"})
NOT_FOUND = "Company not found"


def get_current_user(
    request: Request,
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
    request.scope.setdefault("state", {})["user_id"] = user.id  # for the access log
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_superuser(user: CurrentUser) -> User:
    if not user.is_superuser:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Superusers only")
    return user


Superuser = Annotated[User, Depends(require_superuser)]


@dataclass(frozen=True)
class CompanyContext:
    """The company a request works in, and the user's role there."""

    company: Company
    role: str
    user: User

    @property
    def company_id(self) -> int:
        return self.company.id

    @property
    def can_write(self) -> bool:
        return self.role in WRITER_ROLES


def get_company(
    db: DbSession,
    user: CurrentUser,
    x_company_id: Annotated[
        int | None, Header(description="The company this request works in")
    ] = None,
) -> CompanyContext:
    if x_company_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Choose a company: send its id in the X-Company-Id header",
        )
    row = db.execute(
        select(Company, CompanyMember.role)
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .where(
            Company.id == x_company_id,
            Company.is_active,
            CompanyMember.user_id == user.id,
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND)
    company, role = row
    scope_session(db, [company.id])
    return CompanyContext(company=company, role=role, user=user)


CompanyScope = Annotated[CompanyContext, Depends(get_company)]


def require_company_writer(context: CompanyScope) -> CompanyContext:
    """Analysts and admins of the company may change its data; viewers may only read."""
    if not context.can_write:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Read-only access")
    return context


CompanyWriter = Annotated[CompanyContext, Depends(require_company_writer)]


def require_company_admin(context: CompanyScope) -> CompanyContext:
    """Settings that change what detection flags belong to the company's admins."""
    if context.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admins only")
    return context


CompanyAdmin = Annotated[CompanyContext, Depends(require_company_admin)]


def member_companies(user: User, db: Session) -> list[tuple[Company, str]]:
    """The active companies the user belongs to, with the role in each, by name."""
    return [
        (company, role)
        for company, role in db.execute(
            select(Company, CompanyMember.role)
            .join(CompanyMember, CompanyMember.company_id == Company.id)
            .where(CompanyMember.user_id == user.id, Company.is_active)
            .order_by(Company.name, Company.id)
        )
    ]


@dataclass(frozen=True)
class AllCompanies:
    """Every company the user belongs to, for the read-only consolidated view."""

    companies: list[tuple[Company, str]]
    user: User


def get_all_companies(db: DbSession, user: CurrentUser) -> AllCompanies:
    companies = member_companies(user, db)
    scope_session(db, [company.id for company, _ in companies])
    return AllCompanies(companies=companies, user=user)


MemberCompanies = Annotated[AllCompanies, Depends(get_all_companies)]


def throttle(limit: int, window: float = 60.0) -> Callable[..., None]:
    """A dependency that allows each user `limit` calls per `window` seconds to the routes that
    use it, then answers 429 with Retry-After. Counted in memory, like the login limit."""
    limiter = new_throttle(limit, window)

    def check(user: CurrentUser) -> None:
        wait = limiter.take(user.id)
        if wait:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many requests. Try again in {wait} second(s).",
                headers={"Retry-After": str(wait)},
            )

    return check


def today() -> date:
    """The date overdue and ageing are measured against; tests override it."""
    return date.today()


Today = Annotated[date, Depends(today)]


Llm = Annotated[LLMClient | None, Depends(get_llm)]
"""The configured AI model, or None without a key; tests override `get_llm` with a fake."""


def session_factory() -> SessionFactory:
    """Sessions for work that outlives the request (detection runs); tests override it."""
    return SessionLocal


Sessions = Annotated[SessionFactory, Depends(session_factory)]
