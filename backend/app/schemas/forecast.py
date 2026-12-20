from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.company import CompanyRef
from app.schemas.finance import PartyRef

SeriesName = Literal["sales", "purchases", "cash_in", "cash_out", "cash_balance"]


class OpeningBalance(BaseModel):
    """The cash in the bank at the end of a given day, entered by an admin. Without it no balance
    is forecast: nothing in the books says how much cash the company started with."""

    model_config = ConfigDict(extra="forbid")

    amount: Decimal | None = Field(None, max_digits=14, decimal_places=2)
    as_of: date | None = None

    @model_validator(mode="after")
    def both_or_neither(self) -> "OpeningBalance":
        if (self.amount is None) != (self.as_of is None):
            raise ValueError("give both the amount and the date, or neither")
        return self


class PointView(BaseModel):
    month: str  # YYYY-MM
    predicted: Decimal
    low: Decimal
    high: Decimal
    # what has happened in that month so far (null when the month has not begun, or no figure)
    actual: Decimal | None = None
    complete: bool = False


class HistoryPoint(BaseModel):
    month: str
    actual: Decimal


class BacktestView(BaseModel):
    """What the method would have said for the last six months, from the months before them."""

    months: list[str]
    actual: list[Decimal]
    predicted: list[Decimal]
    # the range is only known for sales and purchases (cash ranges need the later months' errors)
    low: list[Decimal] | None = None
    high: list[Decimal] | None = None
    mae: Decimal
    wape: float | None = None  # mean absolute error as a share of what happened
    coverage: float | None = None  # share of the six months that fell inside the range
    candidates: dict[str, Decimal]  # method -> its mean absolute error over the same months


class SeriesView(BaseModel):
    series: SeriesName
    label: str
    method: str
    method_label: str
    note: str | None = None
    months_of_history: int = 0
    history: list[HistoryPoint]
    points: list[PointView]
    backtest: BacktestView | None = None


class RunView(BaseModel):
    id: int
    created_at: datetime
    as_of: date
    horizon_months: int
    history_months: int
    made_by: str | None = None  # an email address; null for the system


class CashDetail(BaseModel):
    known: list[Decimal]  # from invoices already open
    future: list[Decimal]  # from invoices not yet issued
    open_invoices: int
    left_out_long_overdue: Decimal
    left_out_count: int
    collection_pattern: list[float] | None = None


class ForecastView(BaseModel):
    run: RunView | None = None
    stale: bool = False  # made in an earlier month than today's
    opening_balance: OpeningBalance | None = None
    # the opening balance entered now is not the one this forecast used
    opening_changed: bool = False
    months: list[str] = []
    series: list[SeriesView] = []
    cash: dict[str, CashDetail] = {}
    notes: list[str] = []


class ComparisonRow(BaseModel):
    series: SeriesName
    month: str
    predicted: Decimal
    low: Decimal
    high: Decimal
    actual: Decimal
    error: Decimal  # actual minus predicted
    within_range: bool
    made_on: date
    lead_months: int  # how many months before the month the forecast was made
    run_id: int


class ComparisonSummary(BaseModel):
    series: SeriesName
    label: str
    months: int
    mae: Decimal
    wape: float | None = None
    bias: Decimal  # average of actual minus predicted: positive means forecasts ran low
    in_range: float  # share of months inside the range


class Comparison(BaseModel):
    summary: list[ComparisonSummary]
    rows: list[ComparisonRow]


class ConsolidatedPoint(BaseModel):
    month: str
    predicted: Decimal
    low: Decimal
    high: Decimal
    companies: int  # how many companies' forecasts are in this month's total


class ConsolidatedSeries(BaseModel):
    series: SeriesName
    label: str
    history: list[HistoryPoint]
    points: list[ConsolidatedPoint]


class CompanyForecast(BaseModel):
    company: CompanyRef
    run_id: int | None = None
    as_of: date | None = None
    stale: bool = False
    has_balance: bool = False


class ConsolidatedForecast(BaseModel):
    companies: list[CompanyForecast]
    months: list[str]
    series: list[ConsolidatedSeries]
    notes: list[str] = []


# ---------- behaviour and price trends ----------


class CustomerBehaviour(BaseModel):
    party: PartyRef
    settled: int  # invoices paid in full
    average_days_late: float | None = None
    share_paid_late: float | None = None
    recent_days_late: float | None = None  # invoices settled in the last six months
    earlier_days_late: float | None = None  # settled before that
    open_amount: Decimal
    overdue_amount: Decimal
    trend: Literal["slower", "faster", "steady"] | None = None


class OverduePoint(BaseModel):
    month: str  # month end
    receivable_open: Decimal
    receivable_overdue: Decimal
    payable_open: Decimal
    payable_overdue: Decimal


class PaymentBehaviour(BaseModel):
    as_of: date
    customers: list[CustomerBehaviour]
    overdue_trend: list[OverduePoint]
    average_days_late: float | None = None  # all customers, settled invoices
    note: str | None = None


class PriceMonth(BaseModel):
    month: str
    price: Decimal  # quantity-weighted average unit price paid that month
    quantity: Decimal


class PriceTrend(BaseModel):
    item: str
    suppliers: int
    lines: int
    spend: Decimal
    first_price: Decimal
    latest_price: Decimal
    change_pct: float | None = None  # last three months against the same months a year earlier
    compared: str  # what the change compares, in words
    months: list[PriceMonth]


class PriceTrends(BaseModel):
    as_of: date
    items: list[PriceTrend]
