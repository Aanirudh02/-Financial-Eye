"""One forecast for one company: sales, purchases, cash in, cash out, and the expected balance.

`compute` reads the books as they stand on `as_of` and returns every series with its method, range
and backtest. Nothing is stored here (see app/services/forecasts.py), and nothing dated on or after
the first forecast month is used: the history ends with the last complete month.

Sales and purchases are forecast directly (app/forecast/methods.py). Cash in and out are built
from open invoices and the forecast of new ones (app/forecast/cash.py); that is compared, in the
backtest, with a direct forecast of the payments themselves, and the better of the two over the
last six months is used.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.forecast.books import Books, load_books, month_index, month_start
from app.forecast.cash import SideForecast, side_forecast
from app.forecast.methods import (
    HOLDOUT,
    HORIZON,
    METHOD_LABELS,
    MIN_ERRORS,
    SeriesForecast,
    forecast_series,
    spread,
)
from app.models import CompanySettings, Invoice, Payment

SERIES = ("sales", "purchases", "cash_in", "cash_out", "cash_balance")
LABELS = {
    "sales": "Sales invoiced",
    "purchases": "Purchases invoiced",
    "cash_in": "Money received",
    "cash_out": "Money paid",
    "cash_balance": "Expected cash balance",
}
BOTTOM_UP = "bottom_up"
BOTTOM_UP_LABEL = "Open invoices plus expected new invoices"
BALANCE = "balance"
METHOD_LABELS = METHOD_LABELS | {
    BOTTOM_UP: BOTTOM_UP_LABEL,
    BALANCE: "Opening balance plus the money in and out",
}
# how much lower than the direct forecast's error the bottom-up error must be to be used
BOTTOM_UP_MARGIN = 0.0
CASH_SIDE = {"cash_in": "sales", "cash_out": "purchase"}


@dataclass
class History:
    """Monthly totals up to the month before `start`, aligned on one month axis."""

    first: int  # month index of the first month
    values: dict[str, np.ndarray]

    @property
    def months(self) -> int:
        return len(next(iter(self.values.values())))

    def cut(self, drop: int) -> "History":
        return History(self.first, {name: v[: len(v) - drop] for name, v in self.values.items()})

    def labels(self) -> list[str]:
        return [month_start(self.first + i).strftime("%Y-%m") for i in range(self.months)]


def _trim(values: np.ndarray) -> np.ndarray:
    """Without the leading months before the series began (nothing was invoiced or paid yet)."""
    nonzero = np.flatnonzero(values)
    return values[nonzero[0] :] if len(nonzero) else values[:0]


def monthly_totals(db: Session, company_id: int, upto: date) -> dict[str, dict[int, float]]:
    """Month totals (by month index) of invoices and payments dated up to `upto`: sales,
    purchases, cash_in, cash_out. Cancelled invoices count nowhere."""
    found: dict[str, dict[int, float]] = {name: {} for name in CASH_AND_INVOICE}
    invoice_month = func.date_trunc("month", Invoice.invoice_date)
    payment_month = func.date_trunc("month", Payment.payment_date)
    for month, kind, total in db.execute(
        select(invoice_month, Invoice.invoice_type, func.sum(Invoice.total))
        .where(Invoice.company_id == company_id, Invoice.status != "cancelled",
               Invoice.invoice_date <= upto)
        .group_by(invoice_month, Invoice.invoice_type)
    ):  # fmt: skip
        found["sales" if kind == "sales" else "purchases"][month_index(month)] = float(total)
    for month, direction, total in db.execute(
        select(payment_month, Payment.direction, func.sum(Payment.amount))
        .where(Payment.company_id == company_id, Payment.payment_date <= upto)
        .group_by(payment_month, Payment.direction)
    ):  # fmt: skip
        found["cash_in" if direction == "in" else "cash_out"][month_index(month)] = float(total)
    return found


CASH_AND_INVOICE = ("sales", "purchases", "cash_in", "cash_out")


def load_history(db: Session, company_id: int, start: date) -> History | None:
    """Month totals for every month before `start`, zero where nothing happened. None when the
    company has no activity before that."""
    found = monthly_totals(db, company_id, start - timedelta(days=1))
    seen = [m for series in found.values() for m in series]
    if not seen:
        return None
    first = min(seen)
    axis = range(first, month_index(start))
    return History(
        first,
        {name: np.array([found[name].get(m, 0.0) for m in axis], dtype=float)
         for name in CASH_AND_INVOICE},
    )  # fmt: skip


@dataclass
class SeriesResult:
    series: str
    method: str
    predicted: list[float]
    low: list[float]
    high: list[float]
    note: str | None = None
    backtest: dict | None = None
    months_of_history: int = 0


@dataclass
class Computed:
    as_of: date
    start: date
    horizon: int
    history_months: int
    series: dict[str, SeriesResult] = field(default_factory=dict)
    details: dict = field(default_factory=dict)


def _direct(history: History, name: str) -> SeriesForecast | None:
    return forecast_series(_trim(history.values[name]))


def _bottom_up_at(
    books: Books, history: History, start: date, cutoff: date, horizon: int
) -> dict[str, SideForecast]:
    """Cash in and out for the months from `start`, with the books as of `cutoff` and the
    invoicing forecast made from the history before `start`."""
    out = {}
    for series, kind, invoiced in (("cash_in", "sales", "sales"),
                                   ("cash_out", "purchase", "purchases")):  # fmt: skip
        forecast = _direct(history, invoiced)
        invoicing = forecast.predicted if forecast else [0.0] * horizon
        out[series] = side_forecast(books, kind, cutoff, start, invoicing, horizon)
    return out


def _bottom_up_backtest(
    books: Books, history: History, start: date, horizon: int
) -> dict[str, dict]:
    """Make the bottom-up forecast at the end of each of the last six months, as of that day, and
    compare it with what was then paid. Returns per cash series the errors by lead and the
    six-month comparison (the earliest origin)."""
    found: dict[str, dict] = {
        s: {"errors": [], "predicted": None, "actual": None} for s in ("cash_in", "cash_out")
    }
    if history.months < HOLDOUT + 6:
        return found
    for lag in range(HOLDOUT, 0, -1):
        origin_start = month_start(month_index(start) - lag)
        cutoff = origin_start - timedelta(days=1)
        earlier = history.cut(lag)
        sides = _bottom_up_at(books, earlier, origin_start, cutoff, lag)
        for series, side in sides.items():
            if side.pattern is None:
                continue
            actual = history.values[series][history.months - lag :]
            predicted = np.array(side.total[:lag])
            found[series]["errors"].extend(float(e) for e in actual - predicted)
            if lag == HOLDOUT:
                found[series]["predicted"] = [float(v) for v in predicted]
                found[series]["actual"] = [float(v) for v in actual]
    return found


def _cash_results(
    books: Books,
    history: History,
    as_of: date,
    start: date,
    horizon: int,
    details: dict,
    paid_so_far: dict[str, float],
) -> dict[str, SeriesResult]:
    today_sides = _bottom_up_at(books, history, start, as_of, horizon)
    tested = _bottom_up_backtest(books, history, start, horizon)
    results = {}
    for series, side in today_sides.items():
        past = history.values[series]
        direct = _direct(history, series)
        so_far = paid_so_far.get("in" if series == "cash_in" else "out", 0.0)
        errors = np.array(tested[series]["errors"])
        bottom_up_mae = None
        direct_mae = direct.backtest["mae"] if direct and direct.backtest else None
        backtest = None
        if tested[series]["predicted"] is not None:
            predicted = np.array(tested[series]["predicted"])
            actual = np.array(tested[series]["actual"])
            bottom_up_mae = float(np.abs(predicted - actual).mean())
            total = float(np.abs(actual).sum())
            backtest = {
                "actual": tested[series]["actual"],
                "predicted": tested[series]["predicted"],
                "mae": bottom_up_mae,
                "wape": bottom_up_mae * HOLDOUT / total if total > 0 else None,
                "candidates": {BOTTOM_UP: {"mae": bottom_up_mae,
                                           "predicted": tested[series]["predicted"]}},
            }  # fmt: skip
            if direct and direct.backtest:
                backtest["candidates"][direct.method] = {
                    "mae": direct.backtest["mae"],
                    "predicted": direct.backtest["predicted"],
                }
        use_bottom_up = side.pattern is not None and (
            direct_mae is None
            or bottom_up_mae is None
            or bottom_up_mae <= direct_mae * (1 - BOTTOM_UP_MARGIN)
        )
        if use_bottom_up:
            predicted = np.array(side.total[:horizon])
            below, above = spread(errors, _trim(past))
            low = np.maximum(predicted - below, 0.0)
            high = predicted + above
            note = "; ".join(side.notes) or None
            method = BOTTOM_UP
        elif direct is not None:
            # a direct forecast covers the whole first month; only what is left of it is wanted
            full = np.array(direct.predicted[:horizon])
            predicted = full.copy()
            predicted[0] = max(full[0] - so_far, 0.0)
            low = np.array(direct.low[:horizon])
            high = np.array(direct.high[:horizon])
            low[0] = max(low[0] - so_far, 0.0)
            high[0] = max(high[0] - so_far, 0.0)
            low = np.minimum(low, predicted)
            high = np.maximum(high, predicted)
            method = direct.method
            note = (
                "Too little history to learn when invoices get paid; "
                if side.pattern is None
                else "Open invoices plus new ones did worse in the backtest; "
            ) + "a direct forecast of the payments is used."
        else:
            continue
        results[series] = SeriesResult(
            series, method, [float(v) for v in predicted], [float(v) for v in low],
            [float(v) for v in high], note, backtest, history.months,
        )  # fmt: skip
        details.setdefault("cash", {})[series] = {
            "known": [round(v, 2) for v in side.known],
            "future": [round(v, 2) for v in side.future],
            "open_invoices": side.open_count,
            "left_out_long_overdue": round(side.excluded, 2),
            "left_out_count": side.excluded_count,
            "collection_pattern": (
                [round(p, 4) for p in side.pattern] if side.pattern is not None else None
            ),
            "paid_so_far_this_month": round(so_far, 2),
            "backtest_errors": len(errors),
            "direct_method": direct.method if direct else None,
        }
    return results


def month_payments(db: Session, company_id: int, first: date, last: date) -> dict[str, float]:
    return {
        direction: float(total)
        for direction, total in db.execute(
            select(Payment.direction, func.sum(Payment.amount))
            .where(Payment.company_id == company_id, Payment.payment_date >= first,
                   Payment.payment_date <= last)
            .group_by(Payment.direction)
        )
    }  # fmt: skip


def opening_balance(db: Session, company_id: int) -> tuple[Decimal, date] | None:
    row = db.scalar(select(CompanySettings).where(CompanySettings.company_id == company_id))
    if row is None or row.opening_cash_balance is None or row.opening_cash_date is None:
        return None
    return row.opening_cash_balance, row.opening_cash_date


def _balance_result(
    db: Session,
    company_id: int,
    as_of: date,
    cash_in: SeriesResult,
    cash_out: SeriesResult,
    horizon: int,
    details: dict,
) -> SeriesResult | None:
    opening = opening_balance(db, company_id)
    if opening is None:
        return None
    amount, since = opening
    if since > as_of:
        details["balance_note"] = "The opening balance is dated after the forecast."
        return None
    net = net_cash(db, company_id, since, as_of)
    base = float(amount) + net
    predicted = base + np.cumsum(np.array(cash_in.predicted) - np.array(cash_out.predicted))
    # the in and out errors are treated as independent, so they add up in quadrature
    down = np.sqrt(np.cumsum(
        (np.array(cash_in.predicted) - np.array(cash_in.low)) ** 2
        + (np.array(cash_out.high) - np.array(cash_out.predicted)) ** 2
    ))  # fmt: skip
    up = np.sqrt(np.cumsum(
        (np.array(cash_in.high) - np.array(cash_in.predicted)) ** 2
        + (np.array(cash_out.predicted) - np.array(cash_out.low)) ** 2
    ))  # fmt: skip
    details["opening_balance"] = {
        "amount": str(amount),
        "as_of": since.isoformat(),
        "net_cash_since": round(net, 2),
        "balance_today": round(base, 2),
    }
    return SeriesResult(
        "cash_balance", BALANCE, [float(v) for v in predicted],
        [float(v) for v in predicted - down], [float(v) for v in predicted + up],
        "No backtest: this is the sum of the cash forecasts above.", None, 0,
    )  # fmt: skip


def net_cash(db: Session, company_id: int, after: date, upto: date) -> float:
    """Money in minus money out dated after `after` up to and including `upto`."""
    received = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.company_id == company_id, Payment.direction == "in",
            Payment.payment_date > after, Payment.payment_date <= upto,
        )
    )  # fmt: skip
    paid = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.company_id == company_id, Payment.direction == "out",
            Payment.payment_date > after, Payment.payment_date <= upto,
        )
    )  # fmt: skip
    return float(received) - float(paid)


def _direct_result(series: str, forecast: SeriesForecast) -> SeriesResult:
    return SeriesResult(
        series, forecast.method, forecast.predicted, forecast.low, forecast.high,
        forecast.note, forecast.backtest, forecast.months_of_history,
    )  # fmt: skip


def compute(
    db: Session, company_id: int, as_of: date, horizon: int = HORIZON, books: Books | None = None
) -> Computed | None:
    """The forecast as of `as_of`. None when the company has nothing dated before this month."""
    start = as_of.replace(day=1)
    history = load_history(db, company_id, start)
    if history is None:
        return None
    result = Computed(as_of, start, horizon, history.months)
    for series in ("sales", "purchases"):
        forecast = _direct(history, series)
        if forecast is not None:
            result.series[series] = _direct_result(series, forecast)

    books = books or load_books(db, company_id)
    payments = month_payments(db, company_id, start, as_of)
    result.series |= _cash_results(books, history, as_of, start, horizon, result.details, payments)
    if "cash_in" in result.series and "cash_out" in result.series:
        balance = _balance_result(
            db, company_id, as_of, result.series["cash_in"], result.series["cash_out"],
            horizon, result.details,
        )  # fmt: skip
        if balance is not None:
            result.series["cash_balance"] = balance
    result.details["notes"] = [
        r.note for r in result.series.values() if r.note and r.series not in ("cash_balance",)
    ]
    return result


__all__ = ["BOTTOM_UP", "MIN_ERRORS", "SERIES", "Computed", "compute", "load_history"]
