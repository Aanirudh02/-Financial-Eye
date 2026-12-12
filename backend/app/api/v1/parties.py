from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import or_, select

from app.api.deps import CompanyScope, CompanyWriter, DbSession, Today
from app.api.pagination import Page, Paging, like_pattern, order_by, paginate
from app.models import Party
from app.schemas.dashboard import PartySummary
from app.schemas.party import PartyCreate, PartyOut, PartyType, PartyUpdate
from app.services.dashboard import party_summary
from app.services.normalize import normalize_name
from app.services.parties import DuplicateCodeError, create_party, get_party, update_party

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
    sort: str = "name",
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
    party = update_party(get_or_404(db, ctx.company_id, party_id), changes)
    db.commit()
    return PartyOut.model_validate(party)


@router.get("/{party_id}/summary")
def summary(party_id: int, db: DbSession, ctx: CompanyScope, today: Today) -> PartySummary:
    """Totals, balances and open flags for one customer or supplier."""
    return party_summary(db, get_or_404(db, ctx.company_id, party_id), today)
