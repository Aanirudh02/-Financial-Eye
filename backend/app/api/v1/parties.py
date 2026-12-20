from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import or_, select

from app.api.deps import CompanyScope, CompanyWriter, DbSession, Today
from app.api.pagination import Page, Paging, Sort, like_pattern, order_by, paginate
from app.models import Alert, Party
from app.schemas.alerts import AlertSummary
from app.schemas.dashboard import PartySummary
from app.schemas.party import PartyCreate, PartyOut, PartyType, PartyUpdate
from app.schemas.profile import PartyProfile
from app.services import alerts as alert_service
from app.services import audit
from app.services.dashboard import party_summary
from app.services.normalize import normalize_name
from app.services.parties import (
    DuplicateCodeError,
    PartyInUseError,
    create_party,
    delete_party,
    get_party,
    update_party,
)
from app.services.profiles import party_profile

router = APIRouter(prefix="/parties", tags=["parties"])

SORTABLE = {"name": Party.name_normalized, "code": Party.code, "created_at": Party.created_at}


def get_or_404(db: DbSession, company_id: int, party_id: int) -> Party:
    party = get_party(db, company_id, party_id)
    if party is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Party not found")
    return party


@router.get("")
def list_parties(
    db: DbSession,
    ctx: CompanyScope,
    paging: Paging,
    type: PartyType | None = None,
    q: Annotated[str | None, Query(max_length=100, description="Name or code contains")] = None,
    sort: Sort = "name",
) -> Page[PartyOut]:
    statement = (
        select(Party)
        .where(Party.company_id == ctx.company_id)
        .order_by(order_by(sort, SORTABLE), Party.id)
    )
    if type:
        statement = statement.where(Party.party_type == type)
    if q and q.strip():
        name_part = normalize_name(q)
        conditions = [Party.code.ilike(like_pattern(q.strip()), escape="\\")]
        if name_part:
            conditions.append(Party.name_normalized.like(like_pattern(name_part), escape="\\"))
        statement = statement.where(or_(*conditions))

    rows, total = paginate(db, statement, paging)
    return Page(
        items=[PartyOut.model_validate(row) for row in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create(body: PartyCreate, db: DbSession, ctx: CompanyWriter) -> PartyOut:
    try:
        party = create_party(db, ctx.company_id, **body.model_dump())
    except DuplicateCodeError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    db.commit()
    return PartyOut.model_validate(party)


@router.get("/{party_id}")
def get(party_id: int, db: DbSession, ctx: CompanyScope) -> PartyOut:
    return PartyOut.model_validate(get_or_404(db, ctx.company_id, party_id))


@router.patch("/{party_id}")
def update(party_id: int, body: PartyUpdate, db: DbSession, ctx: CompanyWriter) -> PartyOut:
    changes = body.model_dump(exclude_unset=True)
    if changes.get("name", "") is None:
        raise HTTPException(status_code=422, detail="name cannot be empty")
    if "is_related_party" in changes and changes["is_related_party"] is None:
        raise HTTPException(status_code=422, detail="is_related_party must be true or false")
    party = get_or_404(db, ctx.company_id, party_id)
    was_related = party.is_related_party
    update_party(party, changes)
    if party.is_related_party != was_related:
        audit.record(
            db, ctx.company_id, ctx.user, "party.related_changed", audit.PARTY, party.id,
            code=party.code, is_related_party=party.is_related_party, note=party.related_note,
        )  # fmt: skip
    db.commit()
    return PartyOut.model_validate(party)


@router.delete("/{party_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(party_id: int, db: DbSession, ctx: CompanyWriter) -> None:
    """Only a party without invoices and payments can be deleted."""
    try:
        delete_party(db, get_or_404(db, ctx.company_id, party_id), ctx.user)
    except PartyInUseError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    db.commit()


@router.get("/{party_id}/summary")
def summary(party_id: int, db: DbSession, ctx: CompanyScope, today: Today) -> PartySummary:
    """Totals, balances and open flags for one customer or supplier."""
    return party_summary(db, get_or_404(db, ctx.company_id, party_id), today)


@router.get("/{party_id}/profile")
def profile(party_id: int, db: DbSession, ctx: CompanyScope, today: Today) -> PartyProfile:
    """How the party usually behaves: invoice sizes, payment timing, supplier prices, alerts."""
    return party_profile(db, get_or_404(db, ctx.company_id, party_id), today)


@router.get("/{party_id}/alerts")
def party_alerts(
    party_id: int, db: DbSession, ctx: CompanyScope, paging: Paging
) -> Page[AlertSummary]:
    """The party's investigation history: every alert on its invoices and payments, newest
    first, with status and outcome (including alerts a later run no longer flags)."""
    get_or_404(db, ctx.company_id, party_id)
    statement = alert_service.filtered(
        ctx.company_id, alert_service.AlertFilters(party_id=party_id, include_inactive=True)
    ).order_by(Alert.id.desc())
    rows, total = paginate(db, statement, paging)
    return Page(
        items=alert_service.summaries(db, ctx.company_id, rows),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )
