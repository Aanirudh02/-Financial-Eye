"""Forecasts: make one, read the latest, compare past forecasts with what happened, and the
company-wide figures behind them (how customers pay, how supplier prices move).

Forecasts are estimates. A run is stored and never changed; the page shows the latest."""

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CompanyScope, CompanyWriter, DbSession, MemberCompanies, Today
from app.api.limits import ForecastLimit
from app.schemas.forecast import (
    Comparison,
    ConsolidatedForecast,
    ForecastView,
    PaymentBehaviour,
    PriceTrends,
)
from app.services import behaviour, forecasts

router = APIRouter(prefix="/forecast", tags=["forecast"])


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def make_run(
    db: DbSession, ctx: CompanyWriter, _limit: ForecastLimit, today: Today
) -> ForecastView:
    """Make a new forecast from the books as they stand today. Analysts and admins only."""
    try:
        forecasts.make_run(db, ctx.company_id, ctx.user, today)
    except forecasts.NothingToForecast as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    db.commit()
    return forecasts.latest_view(db, ctx.company_id, today)


@router.get("/latest")
def latest(db: DbSession, ctx: CompanyScope, today: Today) -> ForecastView:
    return forecasts.latest_view(db, ctx.company_id, today)


@router.get("/comparison")
def comparison(db: DbSession, ctx: CompanyScope, today: Today) -> Comparison:
    return forecasts.comparison(db, ctx.company_id, today)


@router.get("/payment-behaviour")
def payment_behaviour(db: DbSession, ctx: CompanyScope, today: Today) -> PaymentBehaviour:
    return behaviour.payment_behaviour(db, ctx.company_id, today)


@router.get("/price-trends")
def price_trends(db: DbSession, ctx: CompanyScope, today: Today) -> PriceTrends:
    return behaviour.price_trends(db, ctx.company_id, today)


@router.get("/consolidated")
def consolidated(db: DbSession, member: MemberCompanies, today: Today) -> ConsolidatedForecast:
    """The latest stored forecast of each of the user's companies, added up (read-only)."""
    return forecasts.consolidated(db, [company for company, _ in member.companies], today)
