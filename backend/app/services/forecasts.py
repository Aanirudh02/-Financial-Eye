"""Forecast runs: make and store one, read the latest, compare stored forecasts with what happened,
and add up the forecasts of the companies a user belongs to.

A run is stored as it was made (the points, the methods, the backtest) and never changed. What
happened is read from the books each time, so a late-entered invoice shows in the comparison.
"""

from calendar import monthrange
from collections import defaultdict
from datetime import date
from decimal import Decimal

import numpy as np
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.forecast import engine
from app.forecast.books import month_index, month_start
from app.forecast.engine import LABELS, METHOD_LABELS, SERIES
from app.forecast.methods import HOLDOUT
from app.models import Company, ForecastPoint, ForecastRun, User
from app.schemas.company import CompanyRef
from app.schemas.forecast import (
    BacktestView,
    CashDetail,
    CompanyForecast,
    Comparison,
    ComparisonRow,
    ComparisonSummary,
    ConsolidatedForecast,
    ConsolidatedPoint,
    ConsolidatedSeries,
    ForecastView,
    HistoryPoint,
    OpeningBalance,
    PointView,
    RunView,
    SeriesView,
)
from app.services import audit

CENT = Decimal("0.01")
HISTORY_SHOWN = 24
RANGE_NOTE = "Ranges add up in quadrature across companies: they assume errors are independent."


class NothingToForecast(Exception):
    """The company has no invoices or payments dated before this month."""


def dec(value: float | Decimal | None) -> Decimal:
    return Decimal(str(round(float(value or 0), 2))).quantize(CENT)


def label(index: int) -> str:
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def month_end(index: int) -> date:
    day = month_start(index)
    return day.replace(day=monthrange(day.year, day.month)[1])


# ---------- making a run ----------


def make_run(db: Session, company_id: int, user: User | None, as_of: date) -> ForecastRun:
    computed = engine.compute(db, company_id, as_of)
    if computed is None or not computed.series:
        raise NothingToForecast(
            "There are not enough invoices and payments before this month to forecast from."
        )
    first = month_index(computed.start)
    run = ForecastRun(
        company_id=company_id,
        as_of=as_of,
        horizon_months=computed.horizon,
        history_months=computed.history_months,
        method_by_series={
            name: {
                "method": result.method,
                "label": METHOD_LABELS.get(result.method, result.method),
                "note": result.note,
                "months_of_history": result.months_of_history,
            }
            for name, result in computed.series.items()
        },
        backtest={
            name: result.backtest | {"months": [label(first - HOLDOUT + i) for i in range(HOLDOUT)]}
            for name, result in computed.series.items()
            if result.backtest
        },
        details=computed.details,
        created_by=user.id if user else None,
    )
    db.add(run)
    db.flush()
    for name, result in computed.series.items():
        for i in range(computed.horizon):
            predicted = dec(result.predicted[i])
            db.add(
                ForecastPoint(
                    company_id=company_id,
                    run_id=run.id,
                    series=name,
                    month=month_start(first + i),
                    predicted=predicted,
                    low=min(dec(result.low[i]), predicted),
                    high=max(dec(result.high[i]), predicted),
                )
            )
    audit.record(
        db, company_id, user, "forecast.run", audit.FORECAST, run.id,
        as_of=as_of, series=sorted(computed.series), history_months=computed.history_months,
    )  # fmt: skip
    db.flush()
    return run


# ---------- reading the latest run ----------


def latest_run(db: Session, company_id: int) -> ForecastRun | None:
    return db.scalar(
        select(ForecastRun)
        .where(ForecastRun.company_id == company_id)
        .order_by(ForecastRun.as_of.desc(), ForecastRun.id.desc())
        .limit(1)
    )


def _opening(db: Session, company_id: int) -> OpeningBalance | None:
    found = engine.opening_balance(db, company_id)
    return OpeningBalance(amount=found[0], as_of=found[1]) if found else None


def _backtest_view(stored: dict | None) -> BacktestView | None:
    if not stored:
        return None
    return BacktestView(
        months=stored["months"],
        actual=[dec(v) for v in stored["actual"]],
        predicted=[dec(v) for v in stored["predicted"]],
        low=[dec(v) for v in stored["low"]] if stored.get("low") else None,
        high=[dec(v) for v in stored["high"]] if stored.get("high") else None,
        mae=dec(stored["mae"]),
        wape=stored.get("wape"),
        coverage=stored.get("coverage"),
        candidates={name: dec(found["mae"]) for name, found in stored["candidates"].items()},
    )


def _opening_changed(run: ForecastRun, now: OpeningBalance | None) -> bool:
    used = (run.details or {}).get("opening_balance")
    if used is None:
        return now is not None
    return (
        now is None or str(now.amount) != used["amount"] or now.as_of.isoformat() != used["as_of"]
    )


def _balance_actual(
    db: Session, company_id: int, run: ForecastRun, month: int, today: date
) -> Decimal | None:
    """The real balance at the end of a finished month, when the opening balance entered now is
    the one the run used."""
    used = (run.details or {}).get("opening_balance")
    now = engine.opening_balance(db, company_id)
    if (
        not used
        or now is None
        or str(now[0]) != used["amount"]
        or now[1].isoformat() != used["as_of"]
    ):
        return None
    end = month_end(month)
    if end >= today or end < now[1]:
        return None
    return dec(float(now[0]) + engine.net_cash(db, company_id, now[1], end))


def latest_view(db: Session, company_id: int, today: date) -> ForecastView:
    run = latest_run(db, company_id)
    opening = _opening(db, company_id)
    if run is None:
        return ForecastView(opening_balance=opening)

    start = month_index(run.as_of.replace(day=1))
    months = [label(start + i) for i in range(run.horizon_months)]
    points = defaultdict(dict)
    for point in db.scalars(
        select(ForecastPoint).where(
            ForecastPoint.company_id == company_id, ForecastPoint.run_id == run.id
        )
    ):
        points[point.series][month_index(point.month)] = point
    totals = engine.monthly_totals(db, company_id, today)
    # the first month's cash figures cover only what was still to come after the run's day
    early = engine.month_payments(db, company_id, month_start(start), run.as_of)

    series_views = []
    for name in SERIES:
        if name not in points:
            continue
        found = run.method_by_series[name]
        history = []
        if name != "cash_balance":
            history = [
                HistoryPoint(month=label(m), actual=dec(v))
                for m, v in sorted(totals[name].items())
                if m < start and m >= start - HISTORY_SHOWN
            ]
        views = []
        for index in sorted(points[name]):
            point = points[name][index]
            complete = month_end(index) < today
            actual = None
            if month_start(index) <= today:
                if name == "cash_balance":
                    actual = _balance_actual(db, company_id, run, index, today)
                else:
                    value = totals[name].get(index, 0.0)
                    if index == start and name in ("cash_in", "cash_out"):
                        value -= early.get("in" if name == "cash_in" else "out", 0.0)
                    actual = dec(value)
            views.append(
                PointView(
                    month=label(index),
                    predicted=point.predicted,
                    low=point.low,
                    high=point.high,
                    actual=actual,
                    complete=complete,
                )  # fmt: skip
            )
        series_views.append(
            SeriesView(
                series=name,
                label=LABELS[name],
                method=found["method"],
                method_label=found["label"],
                note=found.get("note"),
                months_of_history=found.get("months_of_history", 0),
                history=history,
                points=views,
                backtest=_backtest_view((run.backtest or {}).get(name)),
            )
        )

    cash = {}
    for name, found in (run.details or {}).get("cash", {}).items():
        cash[name] = CashDetail(
            known=[dec(v) for v in found["known"]],
            future=[dec(v) for v in found["future"]],
            open_invoices=found["open_invoices"],
            left_out_long_overdue=dec(found["left_out_long_overdue"]),
            left_out_count=found["left_out_count"],
            collection_pattern=found.get("collection_pattern"),
        )
    author = db.get(User, run.created_by) if run.created_by else None
    notes = list((run.details or {}).get("notes", []))
    if (run.details or {}).get("balance_note"):
        notes.append(run.details["balance_note"])
    return ForecastView(
        run=RunView(
            id=run.id,
            created_at=run.created_at,
            as_of=run.as_of,
            horizon_months=run.horizon_months,
            history_months=run.history_months,
            made_by=author.email if author else None,
        ),  # fmt: skip
        stale=month_index(today) > month_index(run.as_of),
        opening_balance=opening,
        opening_changed=_opening_changed(run, opening),
        months=months,
        series=series_views,
        cash=cash,
        notes=notes,
    )


# ---------- stored forecasts against what happened ----------


def comparison(db: Session, company_id: int, today: date) -> Comparison:
    """For every finished month with a forecast made before it began, the latest such forecast
    next to the real figure."""
    this_month = month_index(today)
    candidates = db.execute(
        select(ForecastPoint, ForecastRun)
        .join(
            ForecastRun,
            and_(ForecastRun.id == ForecastPoint.run_id,
                 ForecastRun.company_id == ForecastPoint.company_id),
        )
        .where(
            ForecastPoint.company_id == company_id,
            ForecastPoint.month < month_start(this_month),
            ForecastRun.as_of < ForecastPoint.month,
        )
    )  # fmt: skip
    best: dict[tuple[str, int], tuple[ForecastPoint, ForecastRun]] = {}
    for point, run in candidates:
        key = (point.series, month_index(point.month))
        if key not in best or (run.as_of, run.id) > (best[key][1].as_of, best[key][1].id):
            best[key] = (point, run)
    if not best:
        return Comparison(summary=[], rows=[])

    totals = engine.monthly_totals(db, company_id, today)
    rows = []
    for (series, index), (point, run) in sorted(best.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if series == "cash_balance":
            actual = _balance_actual(db, company_id, run, index, today)
            if actual is None:
                continue
        else:
            actual = dec(totals[series].get(index, 0.0))
        rows.append(
            ComparisonRow(
                series=series,
                month=label(index),
                predicted=point.predicted,
                low=point.low,
                high=point.high,
                actual=actual,
                error=actual - point.predicted,
                within_range=point.low <= actual <= point.high,
                made_on=run.as_of,
                lead_months=index - month_index(run.as_of),
                run_id=run.id,
            )  # fmt: skip
        )

    summary = []
    for series in SERIES:
        mine = [r for r in rows if r.series == series]
        if not mine:
            continue
        errors = np.array([float(r.error) for r in mine])
        actual_total = sum(abs(float(r.actual)) for r in mine)
        summary.append(
            ComparisonSummary(
                series=series,
                label=LABELS[series],
                months=len(mine),
                mae=dec(np.abs(errors).mean()),
                wape=float(np.abs(errors).sum() / actual_total) if actual_total > 0 else None,
                bias=dec(errors.mean()),
                in_range=sum(r.within_range for r in mine) / len(mine),
            )  # fmt: skip
        )
    return Comparison(summary=summary, rows=rows)


# ---------- the companies a user belongs to, added up ----------


def consolidated(db: Session, companies: list[Company], today: date) -> ConsolidatedForecast:
    """The sum of each company's latest stored forecast. A company that has none is listed but adds
    nothing; the balance is shown only when every company in the sum has one."""
    heads: list[CompanyForecast] = []
    views: list[tuple[Company, ForecastRun]] = []
    for company in companies:
        run = latest_run(db, company.id)
        has_balance = False
        if run is not None:
            has_balance = bool(
                db.scalar(
                    select(ForecastPoint.id)
                    .where(ForecastPoint.company_id == company.id,
                           ForecastPoint.run_id == run.id,
                           ForecastPoint.series == "cash_balance")
                    .limit(1)
                )
            )  # fmt: skip
            views.append((company, run))
        heads.append(
            CompanyForecast(
                company=CompanyRef.model_validate(company),
                run_id=run.id if run else None,
                as_of=run.as_of if run else None,
                stale=bool(run) and month_index(today) > month_index(run.as_of),
                has_balance=has_balance,
            )
        )
    notes: list[str] = [RANGE_NOTE]
    if not views:
        return ConsolidatedForecast(companies=heads, months=[], series=[],
                                    notes=["No company has a forecast yet."])  # fmt: skip

    low_down: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    high_up: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    predicted: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    counts: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    history: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    first_month = min(month_index(run.as_of.replace(day=1)) for _, run in views)
    for company, run in views:
        for point in db.scalars(
            select(ForecastPoint).where(
                ForecastPoint.company_id == company.id, ForecastPoint.run_id == run.id
            )
        ):
            index = month_index(point.month)
            predicted[point.series][index] += float(point.predicted)
            low_down[point.series][index] += (float(point.predicted) - float(point.low)) ** 2
            high_up[point.series][index] += (float(point.high) - float(point.predicted)) ** 2
            counts[point.series][index] += 1
        totals = engine.monthly_totals(db, company.id, today)
        for series, found in totals.items():
            for index, value in found.items():
                if first_month - HISTORY_SHOWN <= index < first_month:
                    history[series][index] += value

    with_balance = [h for h in heads if h.run_id is not None and h.has_balance]
    included = [h for h in heads if h.run_id is not None]
    show_balance = bool(with_balance) and len(with_balance) == len(included)
    if not show_balance and with_balance:
        notes.append(
            "The expected balance is not added up: some companies have no opening balance."
        )
    series_out = []
    for name in SERIES:
        if name not in predicted or (name == "cash_balance" and not show_balance):
            continue
        indexes = sorted(predicted[name])
        series_out.append(
            ConsolidatedSeries(
                series=name,
                label=LABELS[name],
                history=[
                    HistoryPoint(month=label(m), actual=dec(history[name][m]))
                    for m in sorted(history.get(name, {}))
                ],  # fmt: skip
                points=[
                    ConsolidatedPoint(
                        month=label(i),
                        predicted=dec(predicted[name][i]),
                        low=max(dec(predicted[name][i] - low_down[name][i] ** 0.5), Decimal(0))
                        if name != "cash_balance"
                        else dec(predicted[name][i] - low_down[name][i] ** 0.5),
                        high=dec(predicted[name][i] + high_up[name][i] ** 0.5),
                        companies=counts[name][i],
                    )
                    for i in indexes
                ],
            )
        )
    differing = {run.as_of.replace(day=1) for _, run in views}
    if len(differing) > 1:
        notes.append("The forecasts were made in different months; months with fewer companies "
                     "than the others are partial.")  # fmt: skip
    months = sorted({p.month for s in series_out for p in s.points})
    return ConsolidatedForecast(companies=heads, months=months, series=series_out, notes=notes)
