from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BankTransaction, Payment
from app.services.normalize import normalize_reference
from scripts.generate_data import generate, write
from tests.helpers import make_invoice, make_party, make_payment

URL = "/api/v1/payments"


@pytest.fixture
def writer(headers_for) -> dict:
    return headers_for("analyst")


@pytest.fixture
def customer(client, writer) -> dict:
    return make_party(client, writer, "customer", "C1")


def payment_body(party_id: int, amount: str, allocations=(), **overrides) -> dict:
    return {
        "direction": "in",
        "party_id": party_id,
        "payment_date": "2026-03-10",
        "amount": amount,
        "method": "bank",
        "allocations": [{"invoice_id": i, "amount": a} for i, a in allocations],
    } | overrides


def test_allocation_updates_invoices(client, writer, customer):
    first = make_invoice(client, writer, customer["id"], invoice_number="A-1")  # 1180.00
    second = make_invoice(client, writer, customer["id"], invoice_number="A-2")
    payment = make_payment(
        client,
        writer,
        customer["id"],
        "2000.00",
        [(first["id"], "1180.00"), (second["id"], "500.00")],
        external_reference="UTR123",
    )
    assert payment["ref_code"] == f"PM-{payment['id']:06d}"
    assert payment["allocated"] == "1680.00"
    assert payment["unallocated"] == "320.00"
    assert {a["invoice"]["ref_code"] for a in payment["allocations"]} == {
        first["ref_code"],
        second["ref_code"],
    }

    first_now = client.get(f"/api/v1/invoices/{first['id']}", headers=writer).json()
    second_now = client.get(f"/api/v1/invoices/{second['id']}", headers=writer).json()
    assert first_now["status"] == "paid" and first_now["balance"] == "0.00"
    assert second_now["status"] == "partial" and second_now["balance"] == "680.00"
    assert second_now["allocations"][0]["payment"]["ref_code"] == payment["ref_code"]

    detail = client.get(f"{URL}/{payment['id']}", headers=writer).json()
    assert detail["allocated"] == "1680.00" and detail["bank_transaction"] is None


def test_payment_without_allocation_is_unallocated(client, writer, customer):
    payment = make_payment(client, writer, customer["id"], "75.50")
    assert payment["allocated"] == "0.00" and payment["unallocated"] == "75.50"


@pytest.mark.parametrize(
    ("allocate", "fragment"),
    [
        ("1180.01", "more than the 1180.00 still due"),
        ("0", "greater than 0"),
    ],
)
def test_allocation_cannot_exceed_balance(client, writer, customer, allocate, fragment):
    invoice = make_invoice(client, writer, customer["id"])
    response = client.post(
        URL,
        json=payment_body(customer["id"], "5000.00", [(invoice["id"], allocate)]),
        headers=writer,
    )
    assert response.status_code == 422
    assert fragment in response.text


def test_allocations_must_fit_payment(client, writer, customer):
    invoice = make_invoice(client, writer, customer["id"])
    over = client.post(
        URL,
        json=payment_body(customer["id"], "100.00", [(invoice["id"], "100.01")]),
        headers=writer,
    )
    assert over.status_code == 422 and "more than the payment amount" in over.text
    twice = client.post(
        URL,
        json=payment_body(customer["id"], "100.00", [(invoice["id"], "10"), (invoice["id"], "10")]),
        headers=writer,
    )
    assert twice.status_code == 422 and "more than once" in twice.text


def test_allocations_must_belong_to_party_and_direction(client, writer, customer):
    supplier = make_party(client, writer, "supplier", "S1")
    other = make_party(client, writer, "customer", "C2")
    theirs = make_invoice(client, writer, other["id"])
    purchase = make_invoice(client, writer, supplier["id"], invoice_type="purchase")

    wrong_party = client.post(
        URL, json=payment_body(customer["id"], "10", [(theirs["id"], "10")]), headers=writer
    )
    assert wrong_party.status_code == 422 and "another party" in wrong_party.text

    wrong_direction = client.post(
        URL, json=payment_body(supplier["id"], "10", [(purchase["id"], "10")]), headers=writer
    )
    assert wrong_direction.status_code == 422 and "needs a customer" in wrong_direction.text

    paid_out = make_payment(
        client, writer, supplier["id"], "10.00", [(purchase["id"], "10.00")], direction="out"
    )
    assert paid_out["direction"] == "out" and paid_out["allocated"] == "10.00"


def test_duplicate_payments_are_saved_with_warnings(client, writer, customer):
    first = make_payment(client, writer, customer["id"], "500.00", external_reference="utr-77")
    same_ref = client.post(
        URL,
        json=payment_body(
            customer["id"], "500.00", payment_date="2026-05-01", external_reference="UTR77"
        ),
        headers=writer,
    ).json()
    assert [w["ref_code"] for w in same_ref["warnings"]] == [first["ref_code"]]
    assert "same reference" in same_ref["warnings"][0]["reason"]

    near = client.post(
        URL, json=payment_body(customer["id"], "500.00", payment_date="2026-03-12"), headers=writer
    ).json()
    assert first["ref_code"] in [w["ref_code"] for w in near["warnings"]]

    different = client.post(URL, json=payment_body(customer["id"], "501.00"), headers=writer).json()
    assert different["warnings"] == []


def test_list_filters(client, writer, customer):
    invoice = make_invoice(client, writer, customer["id"])
    allocated = make_payment(
        client,
        writer,
        customer["id"],
        "100.00",
        [(invoice["id"], "100.00")],
        external_reference="R1",
    )
    loose = make_payment(client, writer, customer["id"], "40.00", payment_date="2026-04-01")

    def codes(**query) -> list[str]:
        response = client.get(URL, params=query, headers=writer)
        assert response.status_code == 200, response.text
        return [item["ref_code"] for item in response.json()["items"]]

    assert codes() == [loose["ref_code"], allocated["ref_code"]]  # newest first
    assert codes(unallocated="true") == [loose["ref_code"]]
    assert codes(unallocated="false") == [allocated["ref_code"]]
    assert codes(q="r1") == [allocated["ref_code"]]
    assert codes(date_from="2026-03-15") == [loose["ref_code"]]
    assert codes(direction="out") == []
    assert codes(sort="amount") == [loose["ref_code"], allocated["ref_code"]]


# ---------- bank matching ----------


def bank_line(db: Session, day: date, amount: str, reference: str | None, direction="in"):
    from app.db.session import COMPANY_SCOPE

    line = BankTransaction(
        company_id=db.info[COMPANY_SCOPE][0],
        txn_date=day,
        description="NEFT",
        external_reference=reference,
        amount=Decimal(amount),
        direction=direction,
    )
    db.add(line)
    db.flush()
    return line


def test_auto_match(client, writer, customer, db: Session):
    by_ref = make_payment(client, writer, customer["id"], "100.00", external_reference="UTR-1")
    twin = make_payment(client, writer, customer["id"], "100.00", external_reference="UTR-2")
    unique = make_payment(client, writer, customer["id"], "333.00", payment_date="2026-03-01")
    make_payment(client, writer, customer["id"], "50.00", payment_date="2026-03-20")
    make_payment(client, writer, customer["id"], "50.00", payment_date="2026-03-21")
    cash = make_payment(client, writer, customer["id"], "77.00", method="cash")

    matched_ref = bank_line(db, date(2026, 3, 11), "100.00", "utr 1")
    matched_unique = bank_line(db, date(2026, 3, 5), "333.00", None)  # cheque, 4 days later
    ambiguous = bank_line(db, date(2026, 3, 21), "50.00", None)
    conflicting = bank_line(db, date(2026, 3, 10), "100.00", "UTR-9")
    too_late = bank_line(db, date(2026, 3, 20), "333.00", None)
    cash_line = bank_line(db, date(2026, 3, 10), "77.00", None)

    response = client.post("/api/v1/bank-transactions/auto-match", headers=writer)
    assert response.status_code == 200, response.text
    assert response.json() == {"matched": 2, "still_unmatched": 4}

    for line in (matched_ref, matched_unique, ambiguous, conflicting, too_late, cash_line):
        db.refresh(line)
    assert matched_ref.matched_payment_id == by_ref["id"]
    assert matched_unique.matched_payment_id == unique["id"]
    assert ambiguous.matched_payment_id is None
    assert conflicting.matched_payment_id is None  # twin has a different reference
    assert too_late.matched_payment_id is None
    assert cash_line.matched_payment_id is None
    assert twin["id"] and cash["id"]

    again = client.post("/api/v1/bank-transactions/auto-match", headers=writer).json()
    assert again == {"matched": 0, "still_unmatched": 4}

    listed = client.get(
        "/api/v1/bank-transactions", params={"matched": "true"}, headers=writer
    ).json()
    assert {item["matched_payment"]["ref_code"] for item in listed["items"]} == {
        by_ref["ref_code"],
        unique["ref_code"],
    }
    detail = client.get(f"{URL}/{by_ref['id']}", headers=writer).json()
    assert detail["bank_transaction"]["ref_code"] == matched_ref.ref_code

    assert (
        client.post("/api/v1/bank-transactions/auto-match", headers=client.headers).status_code
        == 401
    )


def test_auto_match_on_generated_data(client, writer, db: Session, tmp_path):
    """Every generated bank line that came from a payment carries that payment's reference."""
    write(generate(seed=6), tmp_path)
    for entity, name in [
        ("parties", "parties"),
        ("invoices", "invoices"),
        ("payments", "payments"),
        ("bank-transactions", "bank_transactions"),
    ]:
        upload = client.post(
            f"/api/v1/imports/{entity}",
            files={"file": (f"{name}.csv", (tmp_path / f"{name}.csv").read_bytes())},
            headers=writer,
        )
        assert upload.status_code == 201 and upload.json()["status"] == "completed", upload.text

    result = client.post("/api/v1/bank-transactions/auto-match", headers=writer).json()
    lines = list(db.scalars(select(BankTransaction)))
    from_payments = [line for line in lines if line.external_reference]
    matched = [line for line in lines if line.matched_payment_id]
    assert result["matched"] == len(matched)
    # bank charges and interest have no payment; nearly every other line should match
    assert len(matched) >= 0.95 * len(from_payments)
    payments = {p.id: p for p in db.scalars(select(Payment))}
    wrong = [
        line
        for line in matched
        if normalize_reference(payments[line.matched_payment_id].external_reference)
        != normalize_reference(line.external_reference)
    ]
    assert wrong == []
