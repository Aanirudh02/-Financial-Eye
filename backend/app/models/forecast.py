from datetime import date
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Record
from app.models.types import MONEY, company_key, one_of

# sales, purchases: invoiced per month. cash_in, cash_out: money received and paid per month.
# cash_balance: expected balance at the end of the month (only with an opening balance).
FORECAST_SERIES = ("sales", "purchases", "cash_in", "cash_out", "cash_balance")


class ForecastRun(Record):
    """One forecast, made on one day. Append-only: what was predicted stays on record, so it can
    be compared with what happened once the months have passed."""

    __tablename__ = "forecast_runs"
    __table_args__ = (
        CheckConstraint("horizon_months BETWEEN 1 AND 24", name="horizon_valid"),
        UniqueConstraint("company_id", "id"),
        Index("ix_forecast_runs_as_of", "company_id", "as_of", "id"),
    )

    company_id: Mapped[int] = company_key()
    # the day the books were read; the first forecast month is the one containing it
    as_of: Mapped[date]
    horizon_months: Mapped[int]
    history_months: Mapped[int]
    # {"sales": {"method": "holt", ...}, ...}
    method_by_series: Mapped[dict] = mapped_column(JSONB)
    # what each method would have predicted for the six months before, against what happened
    backtest: Mapped[dict] = mapped_column(JSONB)
    # inputs worth keeping: opening balance used, collection pattern, notes
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class ForecastPoint(Record):
    __tablename__ = "forecast_points"
    __table_args__ = (
        one_of("series", *FORECAST_SERIES),
        CheckConstraint("EXTRACT(day FROM month) = 1", name="month_is_first_day"),
        CheckConstraint("low <= predicted AND predicted <= high", name="range_holds_prediction"),
        ForeignKeyConstraint(
            ["company_id", "run_id"],
            ["forecast_runs.company_id", "forecast_runs.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("company_id", "run_id", "series", "month"),
        Index("ix_forecast_points_series_month", "company_id", "series", "month"),
    )

    company_id: Mapped[int] = company_key()
    run_id: Mapped[int] = mapped_column(BigInteger)
    series: Mapped[str]
    month: Mapped[date]  # the first day of the month
    predicted: Mapped[Decimal] = mapped_column(MONEY)
    low: Mapped[Decimal] = mapped_column(MONEY)
    high: Mapped[Decimal] = mapped_column(MONEY)
