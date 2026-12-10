from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import CurrentUser, DbSession, Today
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
    _: CurrentUser,
    today: Today,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Summary:
    _check_range(date_from, date_to)
    return dashboard.summary(db, date_from, date_to, today)


@router.get("/monthly")
def monthly(
    db: DbSession, _: CurrentUser, date_from: date | None = None, date_to: date | None = None
) -> Monthly:
    _check_range(date_from, date_to)
    return dashboard.monthly(db, date_from, date_to)


@router.get("/ageing")
def ageing(db: DbSession, _: CurrentUser, today: Today) -> Ageing:
    return dashboard.ageing(db, today)


@router.get("/top-parties")
def top_parties(
    db: DbSession,
    _: CurrentUser,
    type: PartyType,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[TopParty]:
    _check_range(date_from, date_to)
    return dashboard.top_parties(db, type, date_from, date_to, limit)
