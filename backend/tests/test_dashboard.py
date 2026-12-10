from collections import defaultdict
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Invoice, Payment
from scripts.generate_data import generate, write
from tests.helpers import make_invoice, make_party, make_payment, set_today

URL = "/api/v1/dashboard"
TODAY = date(2026, 6, 15)


@pytest.fixture
def writer(headers_for) -> dict:
    return headers_for("analyst")


def get(client, headers, path, **query) -> dict | list:
    response = client.get(f"{URL}/{path}", params=query, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def one_line(amount: str) -> list[dict]:
    return [{"description": "Goods", "quantity": "1", "unit_price": amount}]


@pytest.fixture
def books(client, writer) -> dict:
    """A small set of records with known figures (no tax, so totals equal prices)."""
    set_today(TODAY)
    customer = make_party(client, writer, "customer", "C1")
    supplier = make_party(client, writer, "supplier", "S1")

    def sale(number, day, due, amount):
        return make_invoice(
            client, writer, customer["id"], invoice_number=number, invoice_date=day,
            due_date=due, tax_pct="0", items=one_line(amount),
        )  # fmt: skip

    current = sale("S-1", "2026-06-01", "2026-06-30", "1000")  # not yet due
    late_20 = sale("S-2", "2026-05-01", "2026-05-26", "2000")  # 20 days overdue
    late_45 = sale("S-3", "2026-04-01", "2026-05-01", "3000")  # 45 days
    late_100 = sale("S-4", "2026-02-01", "2026-03-07", "4000")  # 100 days
    cancelled = sale("S-5", "2026-06-02", "2026-06-30", "9999")
    client.post(f"/api/v1/invoices/{cancelled['id']}/cancel", headers=writer)
    purchase = make_invoice(
        client, writer, supplier["id"], invoice_type="purchase", invoice_number="P-1",
        invoice_date="2026-05-10", due_date="2026-06-09", tax_pct="0", items=one_line("700"),
    )  # fmt: skip

    make_payment(
        client, writer, customer["id"], "2500.00", [(late_20["id"], "2000.00")],
        payment_date="2026-05-20",
    )  # 500 left unallocated  # fmt: skip
    make_payment(
        client, writer, customer["id"], "1000.00", [(late_45["id"], "1000.00")],
        payment_date="2026-06-05",
    )  # fmt: skip
    make_payment(
        client, writer, supplier["id"], "200.00", [(purchase["id"], "200.00")],
        direction="out", payment_date="2026-06-10",
    )  # fmt: skip
    return {"customer": customer, "supplier": supplier, "current": current, "late_100": late_100}


def test_summary(client, writer, books):
    summary = get(client, writer, "summary")
    assert summary["as_of"] == "2026-06-15"
    assert summary["sales_total"] == "10000.00"  # cancelled S-5 excluded
    assert summary["sales_count"] == 4
    assert summary["purchases_total"] == "700.00"
    assert summary["received_total"] == "3500.00"
    assert summary["paid_total"] == "200.00"
    # open sales: S-1 1000, S-3 2000 left, S-4 4000; S-2 is paid
    assert summary["receivables"] == "7000.00"
    assert summary["overdue_receivables"] == "6000.00"
    assert summary["overdue_sales_count"] == 2
    assert summary["payables"] == "500.00"
    assert summary["overdue_payables"] == "500.00"
    assert summary["unallocated_received"] == "500.00"
    assert summary["unallocated_paid"] == "0.00"
    assert summary["open_flags"] == 0


def test_summary_date_range(client, writer, books):
    june = get(client, writer, "summary", date_from="2026-06-01", date_to="2026-06-30")
    assert june["sales_total"] == "1000.00"
    assert june["received_total"] == "1000.00"
    assert june["paid_total"] == "200.00"
    assert june["receivables"] == "7000.00"  # balances ignore the range

    reversed_range = client.get(
        f"{URL}/summary", params={"date_from": "2026-07-01", "date_to": "2026-06-01"},
        headers=writer,
    )  # fmt: skip
    assert reversed_range.status_code == 422


def test_monthly(client, writer, books):
    months = get(client, writer, "monthly")["months"]
    assert [m["month"] for m in months] == ["2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]
    by_month = {m["month"]: m for m in months}
    assert by_month["2026-03"] == {
        "month": "2026-03", "sales": "0.00", "purchases": "0.00", "received": "0.00", "paid": "0.00"
    }  # fmt: skip
    assert by_month["2026-05"]["sales"] == "2000.00"
    assert by_month["2026-05"]["purchases"] == "700.00"
    assert by_month["2026-05"]["received"] == "2500.00"
    assert by_month["2026-06"]["paid"] == "200.00"


def test_ageing(client, writer, books):
    ageing = get(client, writer, "ageing")
    receivables = {row["bucket"]: (row["amount"], row["count"]) for row in ageing["receivables"]}
    assert receivables == {
        "current": ("1000.00", 1),
        "1-30": ("0.00", 0),  # S-2 is paid
        "31-60": ("2000.00", 1),
        "61-90": ("0.00", 0),
        "90+": ("4000.00", 1),
    }
    payables = {row["bucket"]: row["amount"] for row in ageing["payables"]}
    assert payables["1-30"] == "500.00"  # due 9 June, 6 days overdue


def test_top_parties(client, writer, books):
    top = get(client, writer, "top-parties", type="customer")
    assert len(top) == 1
    assert top[0]["party"]["code"] == "C1"
    assert top[0]["invoiced"] == "10000.00"
    assert top[0]["invoice_count"] == 4
    assert top[0]["outstanding"] == "7000.00"
    assert get(client, writer, "top-parties", type="supplier")[0]["outstanding"] == "500.00"


def test_party_summary(client, writer, books):
    response = client.get(f"/api/v1/parties/{books['customer']['id']}/summary", headers=writer)
    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["invoiced_total"] == "10000.00"
    assert summary["invoice_count"] == 4
    assert summary["outstanding"] == "7000.00"
    assert summary["overdue"] == "6000.00"
    assert summary["open_invoice_count"] == 3
    assert summary["payments_total"] == "3500.00"
    assert summary["payment_count"] == 2
    assert summary["unallocated"] == "500.00"
    assert summary["last_invoice_date"] == "2026-06-01"  # cancelled S-5 (2 June) not counted
    assert summary["last_payment_date"] == "2026-06-05"
    assert client.get("/api/v1/parties/999999/summary", headers=writer).status_code == 404


def test_empty_database(client, writer):
    set_today(TODAY)
    assert get(client, writer, "monthly") == {"months": []}
    summary = get(client, writer, "summary")
    assert summary["sales_total"] == "0.00" and summary["receivables"] == "0.00"


def test_figures_match_records_on_generated_data(client, writer, db: Session, tmp_path):
    """Success criterion 2: dashboard totals equal totals computed directly from the rows."""
    write(generate(seed=5), tmp_path)
    for entity, name in [
        ("parties", "parties"),
        ("invoices", "invoices"),
        ("payments", "payments"),
    ]:
        upload = client.post(
            f"/api/v1/imports/{entity}",
            files={"file": (f"{name}.csv", (tmp_path / f"{name}.csv").read_bytes())},
            headers=writer,
        )
        assert upload.status_code == 201 and upload.json()["status"] == "completed", upload.text

    today = date(2026, 12, 1)
    set_today(today)
    invoices = [i for i in db.scalars(select(Invoice)) if i.status != "cancelled"]
    payments = list(db.scalars(select(Payment)))

    def total(values) -> str:
        return str(sum(values, Decimal("0.00")))

    open_sales = [i for i in invoices if i.invoice_type == "sales" and i.status != "paid"]
    summary = get(client, writer, "summary")
    assert summary["sales_total"] == total(i.total for i in invoices if i.invoice_type == "sales")
    assert summary["purchases_total"] == total(
        i.total for i in invoices if i.invoice_type == "purchase"
    )
    assert summary["received_total"] == total(p.amount for p in payments if p.direction == "in")
    assert summary["receivables"] == total(i.total - i.amount_paid for i in open_sales)
    assert summary["overdue_receivables"] == total(
        i.total - i.amount_paid for i in open_sales if i.due_date < today
    )
    assert summary["unallocated_received"] == total(
        p.amount - p.allocated_amount for p in payments if p.direction == "in"
    )

    expected_months = defaultdict(lambda: Decimal("0.00"))
    for invoice in invoices:
        if invoice.invoice_type == "sales":
            expected_months[f"{invoice.invoice_date:%Y-%m}"] += invoice.total
    months = get(client, writer, "monthly")["months"]
    assert {m["month"]: m["sales"] for m in months if m["sales"] != "0.00"} == {
        month: str(amount) for month, amount in expected_months.items()
    }

    ageing = get(client, writer, "ageing")
    assert total(Decimal(row["amount"]) for row in ageing["receivables"]) == summary["receivables"]
    assert total(Decimal(row["amount"]) for row in ageing["payables"]) == summary["payables"]

    top = get(client, writer, "top-parties", type="customer", limit=50)
    assert total(Decimal(row["invoiced"]) for row in top) == summary["sales_total"]
