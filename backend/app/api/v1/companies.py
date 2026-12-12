"""Companies and members. Superusers create companies; company admins manage their members.

A company the caller may not manage answers 404, like any other company they cannot see.
"""

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, Superuser, member_companies
from app.models import Company, User
from app.schemas.company import (
    CompanyCreate,
    CompanyOut,
    CompanyUpdate,
    MemberAdd,
    MemberOut,
    MemberUpdate,
    MyCompany,
)
from app.services import companies as service
from app.services.users import find_by_email

me_router = APIRouter(prefix="/me", tags=["companies"])
router = APIRouter(prefix="/companies", tags=["companies"])


@me_router.get("/companies")
def my_companies(user: CurrentUser, db: DbSession) -> list[MyCompany]:
    return [
        MyCompany(id=c.id, code=c.code, name=c.name, role=role)
        for c, role in member_companies(user, db)
    ]


def _out(db: DbSession, companies: list[Company]) -> list[CompanyOut]:
    counts = service.member_counts(db, [c.id for c in companies])
    return [
        CompanyOut(id=c.id, code=c.code, name=c.name, is_active=c.is_active,
                   member_count=counts.get(c.id, 0), created_at=c.created_at)  # fmt: skip
        for c in companies
    ]


def _managed(db: DbSession, user: User, company_id: int) -> Company:
    company = db.get(Company, company_id)
    if company is None or not service.can_manage(db, user, company_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    return company


def _member_out(member, user: User) -> MemberOut:
    return MemberOut(user_id=user.id, email=user.email, role=member.role,
                     created_at=member.created_at)  # fmt: skip


@router.get("")
def list_companies(user: CurrentUser, db: DbSession) -> list[CompanyOut]:
    """Companies the caller can manage: every company for a superuser, else those they admin."""
    statement = select(Company).order_by(Company.name, Company.id)
    if not user.is_superuser:
        admin_of = [c.id for c, role in member_companies(user, db) if role == "admin"]
        statement = statement.where(Company.id.in_(admin_of))
    return _out(db, list(db.scalars(statement)))


@router.post("", status_code=status.HTTP_201_CREATED)
def create(body: CompanyCreate, db: DbSession, user: Superuser) -> CompanyOut:
    """Create a company. The superuser who creates it becomes its first admin."""
    try:
        company = service.create_company(db, body.code, body.name)
    except service.CompanyError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    service.add_member(db, company, user, "admin")
    db.commit()
    return _out(db, [company])[0]


@router.patch("/{company_id}")
def update(company_id: int, body: CompanyUpdate, db: DbSession, user: Superuser) -> CompanyOut:
    """Rename a company or switch it off. An inactive company is hidden from its members."""
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    for field, value in body.model_dump(exclude_unset=True).items():
        if value is None:
            raise HTTPException(status_code=422, detail=f"{field} cannot be empty")
        setattr(company, field, value)
    db.commit()
    return _out(db, [company])[0]


@router.get("/{company_id}/members")
def list_members(company_id: int, db: DbSession, user: CurrentUser) -> list[MemberOut]:
    _managed(db, user, company_id)
    return [_member_out(m, u) for m, u in service.members(db, company_id)]


@router.post("/{company_id}/members", status_code=status.HTTP_201_CREATED)
def add_member(company_id: int, body: MemberAdd, db: DbSession, user: CurrentUser) -> MemberOut:
    """Add an existing user. Users are created with scripts/create_user.py (no sign-up)."""
    company = _managed(db, user, company_id)
    new_member = find_by_email(db, body.email)
    if new_member is None:
        raise HTTPException(status_code=422, detail="No user has that email address")
    try:
        member = service.add_member(db, company, new_member, body.role)
    except service.CompanyError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    db.commit()
    return _member_out(member, new_member)


def _member_or_404(db: DbSession, company_id: int, user_id: int):
    member = service.membership(db, company_id, user_id)
    if member is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    return member


@router.patch("/{company_id}/members/{user_id}")
def change_role(
    company_id: int, user_id: int, body: MemberUpdate, db: DbSession, user: CurrentUser
) -> MemberOut:
    _managed(db, user, company_id)
    member = _member_or_404(db, company_id, user_id)
    try:
        service.change_role(db, member, body.role)
    except service.CompanyError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    db.commit()
    return _member_out(member, db.get(User, user_id))


@router.delete("/{company_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(company_id: int, user_id: int, db: DbSession, user: CurrentUser) -> Response:
    _managed(db, user, company_id)
    member = _member_or_404(db, company_id, user_id)
    try:
        service.remove_member(db, member)
    except service.CompanyError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
