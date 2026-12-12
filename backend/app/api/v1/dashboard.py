from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import CompanyScope, DbSession, MemberCompanies, Today
from app.schemas.company import CompanyRef, CompanySummary, ConsolidatedSummary
from app.schemas.dashboard import Ageing, Monthly, Summary, TopParty
from app.schemas.party import PartyType
from app.services import dashboard

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _check_range(date_from: date | None, date_to: date | None) -> None:
    if date_from and date_to and date_to < date_from:
        raise HTTPException(status_code=422, detail="date_to is before date_from")


@router.get("/summary")
def summary(
    db: DbSession,
    ctx: CompanyScope,
    today: Today,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Summary:
    _check_range(date_from, date_to)
    return dashboard.summary(db, ctx.company_id, date_from, date_to, today)


@router.get("/monthly")
def monthly(
    db: DbSession, ctx: CompanyScope, date_from: date | None = None, date_to: date | None = None
) -> Monthly:
    _check_range(date_from, date_to)
    return dashboard.monthly(db, ctx.company_id, date_from, date_to)


@router.get("/ageing")
def ageing(db: DbSession, ctx: CompanyScope, today: Today) -> Ageing:
    return dashboard.ageing(db, ctx.company_id, today)


@router.get("/top-parties")
def top_parties(
    db: DbSession,
    ctx: CompanyScope,
    type: PartyType,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[TopParty]:
    _check_range(date_from, date_to)
    return dashboard.top_parties(db, ctx.company_id, type, date_from, date_to, limit)


# ---------- consolidated: every company the user belongs to, added up (read-only) ----------


@router.get("/consolidated/summary")
def consolidated_summary(
    db: DbSession,
    member: MemberCompanies,
    today: Today,
    date_from: date | None = None,
    date_to: date | None = None,
) -> ConsolidatedSummary:
    """The sum over the user's companies, and each company's own figures."""
    _check_range(date_from, date_to)
    parts = [
        CompanySummary(
            company=CompanyRef.model_validate(company),
            summary=dashboard.summary(db, company.id, date_from, date_to, today),
        )
        for company, _role in member.companies
    ]
    total = dashboard.add_summaries([p.summary for p in parts], date_from, date_to, today)
    return ConsolidatedSummary(total=total, companies=parts)


@router.get("/consolidated/monthly")
def consolidated_monthly(
    db: DbSession,
    member: MemberCompanies,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Monthly:
    _check_range(date_from, date_to)
    return dashboard.add_monthly(
        [dashboard.monthly(db, company.id, date_from, date_to) for company, _ in member.companies]
    )


@router.get("/consolidated/ageing")
def consolidated_ageing(db: DbSession, member: MemberCompanies, today: Today) -> Ageing:
    return dashboard.add_ageing(
        [dashboard.ageing(db, company.id, today) for company, _ in member.companies], today
    )
