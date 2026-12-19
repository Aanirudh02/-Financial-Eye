"""Evaluate forecasts on generated companies: forecast from a past day, compare with what happened.

Run from backend/ (about a minute per company; uses the throwaway test database, rolls back):
    .venv\\Scripts\\python -m scripts.evaluate_forecast --seed 42
    .venv\\Scripts\\python -m scripts.evaluate_forecast --seed 7 --size medium

Each origin is the first day of a month; the forecast is made from the books as of that day (only
records dated before are used) and its six months are compared with the months that followed.
Seeds have fixed roles (42 develop, 7 validate, 1234 test, looked at once per phase): this script
refuses 1234 unless --final is given. Months are counted from the first month of the history, and
the windows follow the ML split: 25-30 validate, 31-36 test.

Compared for each series: the method the run chose, each fixed method on its own, and for cash the
bottom-up method on its own. The range is checked as coverage: the share of months that fell inside
(the aim is about 80%).
"""

import argparse
import tempfile
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from tests.database_setup import use_test_database

use_test_database()  # before the app imports: never the development database

from sqlalchemy.orm import Session  # noqa: E402

from app.db.session import engine, scope_session  # noqa: E402
from app.forecast import engine as fe  # noqa: E402
from app.forecast.books import month_index, month_start  # noqa: E402
from app.forecast.methods import HORIZON, offered, predict  # noqa: E402
from app.services.companies import add_member, create_company  # noqa: E402
from app.services.imports import run_import  # noqa: E402
from app.services.users import create_user  # noqa: E402
from scripts.generate_data import generate, write  # noqa: E402

SERIES = ("sales", "purchases", "cash_in", "cash_out")
FIRST_ORIGIN, LAST_ORIGIN = 19, 31  # months with at least 18 months of history behind them


def load(db: Session, seed: int, size: str, months: int) -> tuple[int, date]:
    data = generate(seed=seed, size=size, months=months)
    folder = Path(tempfile.mkdtemp(prefix="forecast-eval-"))
    write(data, folder)
    user = create_user(db, f"evaluate-{seed}@example.com", "password-for-evaluation")
    company = create_company(db, f"EVAL{seed}{size[:1].upper()}", f"Evaluation {seed} {size}")
    add_member(db, company, user, "admin")
    scope_session(db, [company.id])
    for entity in ("parties", "invoices", "payments"):
        name = entity
        path = folder / f"{name}.csv"
        batch = run_import(db, company.id, user, entity, path.name, path.read_bytes(),
                           skip_invalid=False)  # fmt: skip
        assert batch.status == "completed", (entity, batch.errors[:3])
    db.flush()
    first = min(i.invoice_date for i in data.invoices)
    return company.id, first.replace(day=1)


def evaluate(db: Session, company_id: int, first_month: date, last_day: date) -> dict:
    """Per series, the errors of every method at every origin."""
    base = month_index(first_month)
    totals = fe.monthly_totals(db, company_id, last_day)
    found: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    last = month_index(last_day)
    for number in range(FIRST_ORIGIN, LAST_ORIGIN + 1):
        origin = base + number - 1
        start = month_start(origin)
        window = [m for m in range(origin, origin + HORIZON) if m <= last]
        if not window:
            continue
        # a short horizon at the end of the data: compare only the months that exist
        computed = fe.compute(db, company_id, start)
        if computed is None:
            continue
        history = fe.load_history(db, company_id, start)
        today_payments = fe.month_payments(db, company_id, start, start)
        for series in SERIES:
            result = computed.series.get(series)
            if result is None:
                continue
            actual = []
            for m in window:
                value = totals[series].get(m, 0.0)
                if m == origin and series in ("cash_in", "cash_out"):
                    value -= today_payments.get("in" if series == "cash_in" else "out", 0.0)
                actual.append(value)
            n = len(window)
            entry = found[series]
            entry["origin"].append(number)
            entry["actual"].append(np.array(actual))
            entry["chosen"].append(np.array(result.predicted[:n]))
            entry["method"].append(result.method)
            entry["low"].append(np.array(result.low[:n]))
            entry["high"].append(np.array(result.high[:n]))
            past = fe._trim(history.values[series])
            if series in ("sales", "purchases"):
                for name in offered(len(past)):
                    entry[f"fixed:{name}"].append(np.array(predict(name, past, HORIZON)[:n]))
            else:
                cash = computed.details["cash"][series]
                bottom = np.array(cash["known"]) + np.array(cash["future"])
                entry["fixed:bottom_up"].append(bottom[:n])
                for name in offered(len(past)):
                    direct = np.array(predict(name, past, HORIZON)[:n])
                    direct[0] = max(direct[0] - today_payments.get(
                        "in" if series == "cash_in" else "out", 0.0), 0.0)
                    entry[f"fixed:direct {name}"].append(direct)  # fmt: skip
    return found


def score(actuals: list[np.ndarray], predictions: list[np.ndarray]) -> tuple[float, float, float]:
    """(mean absolute error, WAPE, bias) over every month of every origin."""
    errors = np.concatenate([a - p for a, p in zip(actuals, predictions, strict=True)])
    actual = np.concatenate(actuals)
    total = float(np.abs(actual).sum())
    return (float(np.abs(errors).mean()), float(np.abs(errors).sum() / total) if total else 0.0,
            float(errors.mean()))  # fmt: skip


def report(found: dict, label: str) -> None:
    print(f"\n### {label}\n")
    print("| Series | Method | Origins | Months | MAE | WAPE | Bias |")
    print("|---|---|---|---|---|---|---|")
    for series in SERIES:
        entry = found.get(series)
        if not entry:
            continue
        origins = entry["origin"]
        rows = [("chosen by backtest", entry["chosen"])] + [
            (key.removeprefix("fixed:"), entry[key]) for key in entry if key.startswith("fixed:")
        ]
        for name, predictions in rows:
            # a fixed method can lack origins (seasonal needs 24 months): compare like for like
            use = [i for i in range(len(origins)) if i < len(predictions)]
            if len(predictions) != len(origins):
                continue
            mae, wape, bias = score(
                [entry["actual"][i] for i in use], [predictions[i] for i in use]
            )
            print(f"| {series} | {name} | {len(origins)} | "
                  f"{sum(len(entry['actual'][i]) for i in use)} | {mae:,.0f} | {wape:.1%} | "
                  f"{bias:+,.0f} |")  # fmt: skip
        inside = np.concatenate([
            (a >= lo - 1e-6) & (a <= hi + 1e-6)
            for a, lo, hi in zip(entry["actual"], entry["low"], entry["high"], strict=True)
        ])  # fmt: skip
        methods = {m: entry["method"].count(m) for m in set(entry["method"])}
        note = f"*range coverage {inside.mean():.0%}; methods chosen {methods}*"
        print(f"| {series} | {note} | | | | | |")


def window_report(found: dict, first: int, last: int, label: str) -> None:
    """The same table for one origin only (its six months are the window)."""
    picked: dict = defaultdict(lambda: defaultdict(list))
    for series, entry in found.items():
        keep = [i for i, o in enumerate(entry["origin"]) if first <= o <= last]
        for key, values in entry.items():
            if len(values) == len(entry["origin"]):
                picked[series][key] = [values[i] for i in keep]
    report(picked, label)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--size", default="large", choices=["large", "medium"])
    parser.add_argument("--months", type=int, default=36)
    parser.add_argument("--final", action="store_true", help="allow the test seed, 1234")
    args = parser.parse_args()
    if args.seed == 1234 and not args.final:
        raise SystemExit("Seed 1234 is looked at once per phase: pass --final to do it.")

    with engine.connect() as connection:
        transaction = connection.begin()
        db = Session(bind=connection, join_transaction_mode="create_savepoint")
        try:
            company_id, first_month = load(db, args.seed, args.size, args.months)
            last_day = month_start(month_index(first_month) + args.months) - timedelta(days=1)
            found = evaluate(db, company_id, first_month, last_day)
        finally:
            db.close()
            transaction.rollback()
    print(f"# Forecast evaluation: seed {args.seed}, {args.size}, {args.months} months")
    report(found, f"All origins, months {FIRST_ORIGIN} to {LAST_ORIGIN}")
    window_report(found, 25, 25, "Validation window: made at the start of month 25, months 25-30")
    window_report(found, 31, 31, "Test window: made at the start of month 31, months 31-36")


if __name__ == "__main__":
    main()
