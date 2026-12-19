"""Forecast runs through the API, and the cash arithmetic checked by hand."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.forecast import engine
from app.forecast.books import load_books
from app.models import AuditEvent, ForecastPoint, ForecastRun
from tests.helpers import make_invoice, make_party, make_payment, set_today

API = "/api/v1"
TODAY = date(2026, 7, 15)


@pytest.fixture
def analyst(headers_for) -> dict[str, str]:
    return headers_for("analyst")


@pytest.fixture
def admin(headers_for) -> dict[str, str]:
    return headers_for("admin")


def invoice(client, headers, party, number, day: date, due: date, price: str, kind="sales"):
    return make_invoice(
        client, headers, party["id"], invoice_type=kind, invoice_number=number,
        invoice_date=day.isoformat(), due_date=due.isoformat(), tax_pct="0",
        items=[{"description": "Copper wire", "quantity": "1", "unit_price": price}],
    )  # fmt: skip


def settle(client, headers, party, inv, day: date, direction="in"):
    return make_payment(
        client, headers, party["id"], str(inv["total"]), [(inv["id"], str(inv["total"]))],
        payment_date=day.isoformat(), direction=direction,
    )  # fmt: skip


def month_of(year: int, month: int, day: int) -> date:
    return date(year + (month - 1) // 12, (month - 1) % 12 + 1, day)


@pytest.fixture
def trading(client, analyst):
    """Fourteen months, May 2025 to June 2026. Each month a sales invoice of 1,000 on the 5th,
    due 30 days later and paid 40 days after it was issued (ten days late), and a purchase of 600
    on the 10th, due 30 days later and paid on the due date. Then, in July 2026, three sales
    invoices that are still open on 15 July: A (500, due 20 Jul), B (300, due 20 Aug, 100 paid)
    and C (700, from February, due 1 Mar, never paid)."""
    set_today(TODAY)
    customer = make_party(client, analyst, "customer", "C1")
    supplier = make_party(client, analyst, "supplier", "S1")
    for index in range(14):
        sale_day = month_of(2025, index + 5, 5)
        sale = invoice(client, analyst, customer, f"S{index}", sale_day,
                       sale_day + timedelta(days=30), "1000.00")  # fmt: skip
        settle(client, analyst, customer, sale, sale_day + timedelta(days=40))
        buy_day = month_of(2025, index + 5, 10)
        buy = invoice(client, analyst, supplier, f"P{index}", buy_day,
                      buy_day + timedelta(days=30), "600.00", "purchase")  # fmt: skip
        settle(client, analyst, supplier, buy, buy_day + timedelta(days=30), "out")
    a = invoice(client, analyst, customer, "A", date(2026, 7, 1), date(2026, 7, 20), "500.00")
    b = invoice(client, analyst, customer, "B", date(2026, 7, 2), date(2026, 8, 20), "300.00")
    make_payment(client, analyst, customer["id"], "100.00", [(b["id"], "100.00")],
                 payment_date="2026-07-10")  # fmt: skip
    c = invoice(client, analyst, customer, "C", date(2026, 2, 1), date(2026, 3, 1), "700.00")
    return {"customer": customer, "supplier": supplier, "a": a, "b": b, "c": c}


# ---------- the cash arithmetic ----------


def test_open_invoices_are_expected_on_their_due_date_plus_the_partys_delay(db, company, trading):
    computed = engine.compute(db, company.id, TODAY)
    known = computed.details["cash"]["cash_in"]
    # A is due 20 Jul and this customer pays 10 days late: 30 Jul, July. B's balance is 200,
    # due 20 Aug plus 10: 30 Aug, the second month.
    assert known["known"][:2] == [500.0, 200.0] and sum(known["known"][2:]) == 0
    # C is more than 90 days past even its expected day: reported, not counted
    assert known["left_out_long_overdue"] == 700.0 and known["left_out_count"] == 1
    assert known["open_invoices"] == 3


def test_the_delay_is_the_figure_on_the_partys_profile(client, db, company, analyst, trading):
    profile = client.get(f"{API}/parties/{trading['customer']['id']}/profile", headers=analyst)
    delays = load_books(db, company.id).delays(TODAY, "sales")
    average, settled = delays.by_party[trading["customer"]["id"]]
    assert average == profile.json()["average_days_late"] == 10.0
    assert settled == profile.json()["settled_count"]


def test_new_invoices_are_paid_out_by_the_usual_collection_pattern(db, company, trading):
    books = load_books(db, company.id)
    pattern = books.collection_pattern(TODAY, "sales")
    # invoiced on the 5th and paid 40 days later: always in the next month
    assert pattern[:3] == pytest.approx([0.0, 1.0, 0.0], abs=1e-9)
    computed = engine.compute(db, company.id, TODAY)
    cash = computed.details["cash"]["cash_in"]
    sales = computed.series["sales"].predicted
    issued = 800.0  # A and B are this month's sales so far; C is from February
    # the rest of July's invoicing is paid in August, and August's in September
    assert cash["future"][0] == 0.0
    assert cash["future"][1] == pytest.approx(max(sales[0] - issued, 0.0), abs=0.01)
    assert cash["future"][2] == pytest.approx(sales[1], abs=0.01)


def test_the_books_as_of_a_day_ignore_everything_later(client, db, company, analyst, trading):
    cutoff = date(2026, 3, 31)
    before = load_books(db, company.id)
    snapshot = (
        sorted((i.id, round(b, 2)) for i, b in before.open_balances(cutoff, "sales")),
        before.delays(cutoff, "sales").by_party,
        before.collection_pattern(cutoff, "sales"),
    )
    # more activity after the cutoff, including a payment on an old invoice
    customer = trading["customer"]
    later = invoice(client, analyst, customer, "LATE", date(2026, 4, 1), date(2026, 4, 30),
                    "9999.00")  # fmt: skip
    settle(client, analyst, customer, later, date(2026, 6, 1))
    make_payment(client, analyst, customer["id"], "700.00", [(trading["c"]["id"], "700.00")],
                 payment_date="2026-05-20")  # fmt: skip
    after = load_books(db, company.id)
    assert (
        sorted((i.id, round(b, 2)) for i, b in after.open_balances(cutoff, "sales")),
        after.delays(cutoff, "sales").by_party,
        after.collection_pattern(cutoff, "sales"),
    ) == snapshot
    # the same forecast, made at the end of March, does not move either
    first = engine.compute(db, company.id, date(2026, 4, 1))
    second = engine.compute(db, company.id, date(2026, 4, 1))
    assert first.series["sales"].predicted == second.series["sales"].predicted
    assert first.history_months == 11  # May 2025 to March 2026


def test_the_history_ends_with_the_last_complete_month(db, company, trading):
    computed = engine.compute(db, company.id, TODAY)
    assert computed.history_months == 14 and computed.start == date(2026, 7, 1)
    assert set(computed.series) == {"sales", "purchases", "cash_in", "cash_out"}  # no balance


# ---------- the opening balance and the expected balance ----------


def test_the_balance_is_shown_only_with_an_opening_balance(client, analyst, admin, trading):
    run = client.post(f"{API}/forecast/runs", headers=analyst)
    assert run.status_code == 201, run.text
    assert "cash_balance" not in {s["series"] for s in run.json()["series"]}
    assert run.json()["opening_balance"] is None

    body = {"amount": "10000.00", "as_of": "2026-06-30"}
    url = f"{API}/settings/opening-balance"
    assert client.put(url, json=body, headers=analyst).status_code == 403
    assert client.put(url, json=body, headers=admin).status_code == 200
    changed = client.get(f"{API}/forecast/latest", headers=analyst).json()
    assert changed["opening_changed"] is True  # the stored forecast predates it

    view = client.post(f"{API}/forecast/runs", headers=analyst).json()
    assert view["opening_changed"] is False
    series = {s["series"]: s for s in view["series"]}
    # since 30 June: money in 1,000 (June's invoice, 15 Jul) + 100 (B); money out 600 (10 Jul)
    balance_today = 10000 + 1000 + 100 - 600
    first = lambda name: Decimal(series[name]["points"][0]["predicted"])  # noqa: E731
    assert Decimal(series["cash_balance"]["points"][0]["predicted"]) == (
        Decimal(balance_today) + first("cash_in") - first("cash_out")
    ).quantize(Decimal("0.01"))
    # each later month adds that month's net cash
    second = Decimal(series["cash_balance"]["points"][1]["predicted"])
    net = Decimal(series["cash_in"]["points"][1]["predicted"]) - Decimal(
        series["cash_out"]["points"][1]["predicted"]
    )
    assert second == (Decimal(series["cash_balance"]["points"][0]["predicted"]) + net).quantize(
        Decimal("0.01")
    )


def test_the_opening_balance_is_validated_and_audited(client, db, company, admin):
    put = lambda body: client.put(f"{API}/settings/opening-balance", json=body, headers=admin)  # noqa: E731
    set_today(TODAY)
    assert put({"amount": "100.00", "as_of": None}).status_code == 422  # both or neither
    assert put({"amount": "100.00", "as_of": "2026-12-01"}).status_code == 422  # not the future
    assert put({"amount": "-250.50", "as_of": "2026-07-01"}).status_code == 200  # an overdraft
    assert client.get(f"{API}/settings/opening-balance", headers=admin).json() == {
        "amount": "-250.50", "as_of": "2026-07-01",
    }  # fmt: skip
    assert put({"amount": None, "as_of": None}).status_code == 200  # removed
    actions = list(db.scalars(select(AuditEvent.action).where(AuditEvent.company_id == company.id)))
    assert actions.count("settings.opening_balance_changed") == 2


# ---------- running, reading, and who may ----------


def test_only_writers_make_a_forecast_and_anyone_reads_it(client, headers_for, trading):
    viewer = headers_for("viewer")
    assert client.get(f"{API}/forecast/latest", headers=viewer).json()["run"] is None
    assert client.post(f"{API}/forecast/runs", headers=viewer).status_code == 403
    made = client.post(f"{API}/forecast/runs", headers=headers_for("analyst"))
    assert made.status_code == 201
    seen = client.get(f"{API}/forecast/latest", headers=viewer).json()
    assert seen["run"]["id"] == made.json()["run"]["id"] and seen["stale"] is False
    assert seen["months"] == ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"]


def test_a_run_is_stored_and_audited(client, db, company, analyst, trading):
    view = client.post(f"{API}/forecast/runs", headers=analyst).json()
    run = db.get(ForecastRun, view["run"]["id"])
    assert run.as_of == TODAY and run.horizon_months == 6 and run.history_months == 14
    assert set(run.method_by_series) == {"sales", "purchases", "cash_in", "cash_out"}
    assert db.scalar(select(func.count()).select_from(ForecastPoint)) == 24
    for point in db.scalars(select(ForecastPoint)):
        assert point.low <= point.predicted <= point.high and point.month.day == 1
    assert "forecast.run" in set(db.scalars(select(AuditEvent.action)))
    # the sales backtest is the last six complete months, from the months before them
    backtest = run.backtest["sales"]
    assert backtest["months"][0] == "2026-01" and backtest["months"][-1] == "2026-06"
    assert len(backtest["actual"]) == len(backtest["predicted"]) == 6


def test_a_company_with_nothing_to_forecast_is_told_so(client, headers_for, db):
    from tests.conftest import new_company

    empty = new_company(db, "Empty")
    headers = headers_for("analyst", in_company=empty)
    response = client.post(f"{API}/forecast/runs", headers=headers)
    assert response.status_code == 422 and "not enough" in response.json()["detail"]


def test_a_forecast_made_in_an_earlier_month_is_stale(client, analyst, trading):
    client.post(f"{API}/forecast/runs", headers=analyst)
    set_today(date(2026, 8, 3))
    assert client.get(f"{API}/forecast/latest", headers=analyst).json()["stale"] is True


# ---------- stored forecasts against what happened ----------


def test_stored_forecasts_are_compared_with_what_happened(client, analyst, trading):
    first = client.post(f"{API}/forecast/runs", headers=analyst).json()["run"]["id"]
    # the next months happen: August sales are 1,500
    customer = trading["customer"]
    invoice(client, analyst, customer, "AUG", date(2026, 8, 5), date(2026, 9, 4), "1500.00")
    set_today(date(2026, 8, 10))
    during = client.post(f"{API}/forecast/runs", headers=analyst).json()["run"]["id"]
    set_today(date(2026, 9, 5))

    comparison = client.get(f"{API}/forecast/comparison", headers=analyst).json()
    sales = [r for r in comparison["rows"] if r["series"] == "sales"]
    # July's forecast was made during July and September has not finished: only August counts
    assert [r["month"] for r in sales] == ["2026-08"]
    row = sales[0]
    assert row["run_id"] == first and row["run_id"] != during  # made before the month began
    assert row["lead_months"] == 1 and row["made_on"] == "2026-07-15"
    assert Decimal(row["actual"]) == Decimal("1500.00")
    assert Decimal(row["error"]) == Decimal(row["actual"]) - Decimal(row["predicted"])
    inside = Decimal(row["low"]) <= Decimal("1500.00") <= Decimal(row["high"])
    assert row["within_range"] == inside
    summary = {s["series"]: s for s in comparison["summary"]}
    assert summary["sales"]["months"] == 1
    assert Decimal(summary["sales"]["mae"]) == abs(Decimal(row["error"]))


def test_nothing_is_compared_before_a_month_has_finished(client, analyst, trading):
    client.post(f"{API}/forecast/runs", headers=analyst)
    assert client.get(f"{API}/forecast/comparison", headers=analyst).json() == {
        "summary": [], "rows": [],
    }  # fmt: skip


def test_the_latest_forecast_shows_what_has_happened_so_far(client, analyst, trading):
    client.post(f"{API}/forecast/runs", headers=analyst)
    view = client.get(f"{API}/forecast/latest", headers=analyst).json()
    sales = next(s for s in view["series"] if s["series"] == "sales")
    july = sales["points"][0]
    assert Decimal(july["actual"]) == Decimal("800.00")  # A (500) and B (300); C is February's
    assert july["complete"] is False and sales["points"][1]["actual"] is None


# ---------- how customers pay, and supplier prices ----------


def test_how_customers_pay(client, analyst, trading):
    body = client.get(f"{API}/forecast/payment-behaviour", headers=analyst).json()
    assert body["as_of"] == "2026-07-15" and body["average_days_late"] == 10.0
    [customer] = body["customers"]
    assert customer["party"]["code"] == "C1" and customer["settled"] == 14
    assert customer["average_days_late"] == 10.0 and customer["share_paid_late"] == 1.0
    assert customer["trend"] == "steady"  # ten days late in both halves
    # A 500 + B 200 (after the 100 paid) + C 700; only C is past its due date
    assert Decimal(customer["open_amount"]) == Decimal("1400.00")
    assert Decimal(customer["overdue_amount"]) == Decimal("700.00")
    months = {p["month"]: p for p in body["overdue_trend"]}
    assert len(months) == 12 and list(months)[-1] == "2026-07"
    # at the end of June: June's invoice (1,000, due 5 Jul) and C were open; only C was overdue
    june = months["2026-06"]
    assert Decimal(june["receivable_open"]) == Decimal("1700.00")
    assert Decimal(june["receivable_overdue"]) == Decimal("700.00")
    # purchases were all paid on their due date, so nothing was ever overdue on the payable side
    assert Decimal(june["payable_open"]) == Decimal("600.00")  # June's, paid on 10 Jul
    assert Decimal(june["payable_overdue"]) == 0


def test_a_customer_who_starts_paying_slower_is_flagged(client, analyst):
    set_today(date(2026, 8, 31))
    customer = make_party(client, analyst, "customer", "SLOW")
    # three invoices settled long ago, on their due date; three settled recently, 20 days late
    for number, (issued, paid_on) in enumerate(
        [(date(2026, 1, 5), date(2026, 2, 4)), (date(2026, 1, 12), date(2026, 2, 11)),
         (date(2026, 1, 19), date(2026, 2, 18)), (date(2026, 6, 5), date(2026, 7, 25)),
         (date(2026, 6, 12), date(2026, 8, 1)), (date(2026, 6, 19), date(2026, 8, 8))]
    ):  # fmt: skip
        due = issued + timedelta(days=30)
        inv = invoice(client, analyst, customer, f"N{number}", issued, due, "100.00")
        settle(client, analyst, customer, inv, paid_on)
    [row] = client.get(f"{API}/forecast/payment-behaviour", headers=analyst).json()["customers"]
    assert row["earlier_days_late"] == 0.0 and row["recent_days_late"] == 20.0
    assert row["trend"] == "slower"


def test_supplier_price_trends(client, analyst, trading):
    items = client.get(f"{API}/forecast/price-trends", headers=analyst).json()["items"]
    [wire] = items
    assert wire["item"] == "Copper wire" and wire["suppliers"] == 1 and wire["lines"] == 14
    assert Decimal(wire["latest_price"]) == Decimal("600.00") and wire["change_pct"] == 0.0
    assert "year earlier" in wire["compared"]
    assert wire["months"][0]["month"] == "2025-05" and wire["months"][-1]["month"] == "2026-06"
