"""Companies and their members.

Superusers create companies. A company's members are managed by its admins (or a superuser).
A company always keeps at least one admin.
"""

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import widen_scope
from app.models import COMPANY_ROLES, Company, CompanyMember, CompanySettings, User
from app.services.normalize import normalize_code


class CompanyError(Exception):
    """The change is not allowed; the message says why (HTTP 409)."""


def find_company(db: Session, code: str) -> Company | None:
    return db.scalar(select(Company).where(Company.code == normalize_code(code)))


def create_company(db: Session, code: str, name: str) -> Company:
    """A new company with default settings. The caller adds its first admin."""
    code = normalize_code(code)
    if find_company(db, code):
        raise CompanyError(f"A company with code {code} already exists")
    company = Company(code=code, name=name.strip())
    try:
        with db.begin_nested():
            db.add(company)
            db.flush()
    except IntegrityError as error:
        raise CompanyError(f"A company with code {code} already exists") from error
    widen_scope(db, company.id)  # row-level security protects the settings row
    db.add(CompanySettings(company_id=company.id))
    db.flush()
    return company


def membership(db: Session, company_id: int, user_id: int) -> CompanyMember | None:
    return db.scalar(
        select(CompanyMember).where(
            CompanyMember.company_id == company_id, CompanyMember.user_id == user_id
        )
    )


def can_manage(db: Session, user: User, company_id: int) -> bool:
    if user.is_superuser:
        return True
    member = membership(db, company_id, user.id)
    return member is not None and member.role == "admin"


def members(db: Session, company_id: int) -> list[tuple[CompanyMember, User]]:
    return list(
        db.execute(
            select(CompanyMember, User)
            .join(User, User.id == CompanyMember.user_id)
            .where(CompanyMember.company_id == company_id)
            .order_by(User.email)
        ).all()
    )


def member_counts(db: Session, company_ids: list[int]) -> dict[int, int]:
    if not company_ids:
        return {}
    rows = db.execute(
        select(CompanyMember.company_id, func.count())
        .where(CompanyMember.company_id.in_(company_ids))
        .group_by(CompanyMember.company_id)
    )
    return dict(rows.all())


def _check_role(role: str) -> None:
    if role not in COMPANY_ROLES:
        raise ValueError(f"role must be one of {', '.join(COMPANY_ROLES)}")


def add_member(db: Session, company: Company, user: User, role: str) -> CompanyMember:
    _check_role(role)
    if membership(db, company.id, user.id):
        raise CompanyError(f"{user.email} is already a member of {company.name}")
    member = CompanyMember(company_id=company.id, user_id=user.id, role=role)
    db.add(member)
    db.flush()
    return member


def _admin_count(db: Session, company_id: int) -> int:
    """Locks the company row first, so two admins cannot demote each other at the same moment."""
    db.execute(select(Company.id).where(Company.id == company_id).with_for_update())
    return db.scalar(
        select(func.count())
        .select_from(CompanyMember)
        .where(CompanyMember.company_id == company_id, CompanyMember.role == "admin")
    ) or 0


def change_role(db: Session, member: CompanyMember, role: str) -> None:
    _check_role(role)
    if member.role == "admin" and role != "admin" and _admin_count(db, member.company_id) == 1:
        raise CompanyError("A company needs at least one admin")
    member.role = role
    db.flush()


def remove_member(db: Session, member: CompanyMember) -> None:
    if member.role == "admin" and _admin_count(db, member.company_id) == 1:
        raise CompanyError("A company needs at least one admin")
    db.delete(member)
    db.flush()
