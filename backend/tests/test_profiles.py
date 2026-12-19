"""Party profiles, approval-limit settings and the related-party fields."""

from contextlib import nullcontext
from datetime import date

import pytest

from app.api.deps import session_factory
from app.main import app
from tests.helpers import make_invoice, make_party, make_payment, set_today

API = "/api/v1"


@pytest.fixture
def writer(headers_for) -> dict[str, str]:
    return headers_for("analyst")


def invoice(client, headers, party, number, day, due, price="100.00", qty="1", **extra):
    return make_invoice(
        client, headers, party["id"], invoice_number=number, invoice_date=day, due_date=due,
        tax_pct="0",
        items=[{"description": "Copper wire", "quantity": qty, "unit_price": price}], **extra,
    )  # fmt: skip


def test_customer_profile_figures(client, writer):
    set_today(date(2026, 6, 15))
    customer = make_party(client, writer, "customer", "C1")
    # due 10 Jan, paid 20 Jan (10 days late); due 10 Feb, paid on the day; due 10 Mar, unpaid
    a = invoice(client, writer, customer, "A", "2026-01-01", "2026-01-10", "100.00")
    b = invoice(client, writer, customer, "B", "2026-02-01", "2026-02-10", "200.00")
    invoice(client, writer, customer, "C", "2026-03-01", "2026-03-10", "600.00")
    make_payment(client, writer, customer["id"], "100.00", [(a["id"], "100.00")],
                 payment_date="2026-01-20")  # fmt: skip
    make_payment(client, writer, customer["id"], "200.00", [(b["id"], "200.00")],
                 payment_date="2026-02-10")  # fmt: skip

    body = client.get(f"{API}/parties/{customer['id']}/profile", headers=writer).json()
    assert body["invoice_count"] == 3
    assert float(body["average_invoice"]) == 300.0
    assert float(body["median_invoice"]) == 200.0
    assert float(body["largest_invoice"]) == 600.0
    assert body["settled_count"] == 2
    assert body["average_days_late"] == 5.0  # (10 + 0) / 2
    assert body["share_paid_late"] == 0.5
    assert body["open_overdue_count"] == 1
    assert body["first_activity"] == "2026-01-01" and body["last_activity"] == "2026-03-01"
    months = {m["month"]: m for m in body["overdue_by_month"]}
    assert len(months) == 12 and list(months)[-1] == "2026-06"
    assert months["2026-01"] == {"month": "2026-01", "due": 1, "late": 1, "average_days_late": 10.0}
    assert months["2026-02"]["late"] == 0 and months["2026-02"]["average_days_late"] is None
    assert months["2026-03"]["late"] == 1  # unpaid and past due
    assert body["items"] == []  # customers have no supplier price table
    assert body["alerts"]["total"] == 0


def test_a_party_without_activity_has_an_empty_profile(client, writer):
    customer = make_party(client, writer, "customer", "C1")
    body = client.get(f"{API}/parties/{customer['id']}/profile", headers=writer).json()
    assert body["invoice_count"] == 0 and body["average_invoice"] is None
    assert body["first_activity"] is None and body["average_days_late"] is None


def test_cancelled_invoices_count_nowhere(client, writer):
    customer = make_party(client, writer, "customer", "C1")
    keep = invoice(client, writer, customer, "A", "2026-01-01", "2026-01-31", "100.00")
    gone = invoice(client, writer, customer, "B", "2026-01-02", "2026-02-01", "900.00")
    assert client.post(f"{API}/invoices/{gone['id']}/cancel", headers=writer).status_code == 200
    body = client.get(f"{API}/parties/{customer['id']}/profile", headers=writer).json()
    assert body["invoice_count"] == 1 and float(body["largest_invoice"]) == float(keep["total"])


def test_supplier_prices_against_other_suppliers(client, writer):
    set_today(date(2026, 6, 15))
    mine = make_party(client, writer, "supplier", "S1")
    for code, price in (("S2", "100.00"), ("S3", "110.00")):
        other = make_party(client, writer, "supplier", code)
        invoice(client, writer, other, f"{code}-1", "2026-05-01", "2026-05-31", price,
                invoice_type="purchase")  # fmt: skip
    invoice(client, writer, mine, "M1", "2026-03-01", "2026-03-31", "100.00",
            invoice_type="purchase")  # fmt: skip
    invoice(client, writer, mine, "M2", "2026-05-20", "2026-06-19", "126.00",
            invoice_type="purchase")  # fmt: skip

    body = client.get(f"{API}/parties/{mine['id']}/profile", headers=writer).json()
    [item] = body["items"]
    assert item["item"] == "Copper wire" and item["lines"] == 2
    assert float(item["first_price"]) == 100.0 and float(item["latest_price"]) == 126.0
    assert item["change_pct"] == 26.0
    assert item["others_suppliers"] == 2 and float(item["others_median_price"]) == 105.0
    assert item["versus_others_pct"] == 20.0


def test_one_other_supplier_is_not_a_comparison(client, writer):
    mine = make_party(client, writer, "supplier", "S1")
    other = make_party(client, writer, "supplier", "S2")
    invoice(client, writer, other, "S2-1", "2026-05-01", "2026-05-31", "100.00",
            invoice_type="purchase")  # fmt: skip
    invoice(client, writer, mine, "M1", "2026-05-20", "2026-06-19", "300.00",
            invoice_type="purchase")  # fmt: skip
    [item] = client.get(f"{API}/parties/{mine['id']}/profile", headers=writer).json()["items"]
    assert item["others_median_price"] is None and item["versus_others_pct"] is None
    assert item["change_pct"] is None  # a single line has no change


def test_profile_counts_alerts_by_level_signal_and_outcome(client, writer, db):
    app.dependency_overrides[session_factory] = lambda: lambda: nullcontext(db)
    customer = make_party(client, writer, "customer", "C1")
    invoice(client, writer, customer, "DUP", "2026-03-01", "2026-03-31")
    invoice(client, writer, customer, "DUP", "2026-03-01", "2026-03-31")
    assert client.post(f"{API}/detection/runs", headers=writer).status_code == 202
    flags = client.get(f"{API}/parties/{customer['id']}/profile", headers=writer).json()["alerts"]
    assert flags["total"] == flags["active"] == 1
    assert sum(flags["by_level"].values()) == 1
    assert any(code.startswith("DUP_INVOICE") for code in flags["by_signal"])
    assert flags["by_outcome"] == {} and flags["false_alarms"] == 0

    alert = client.get(f"{API}/alerts", headers=writer).json()["items"][0]
    done = client.patch(f"{API}/alerts/{alert['id']}", headers=writer,
                        json={"status": "resolved", "outcome": "duplicate_entry"})  # fmt: skip
    assert done.status_code == 200, done.text
    flags = client.get(f"{API}/parties/{customer['id']}/profile", headers=writer).json()["alerts"]
    assert flags["by_outcome"] == {"duplicate_entry": 1}


def test_viewers_can_read_a_profile(client, headers_for, writer):
    customer = make_party(client, writer, "customer", "C1")
    viewer = headers_for("viewer")
    assert client.get(f"{API}/parties/{customer['id']}/profile", headers=viewer).status_code == 200


# ---------- related parties ----------


def test_related_party_flag_is_stored_and_audited(client, writer, db):
    from sqlalchemy import select

    from app.models import AuditEvent

    party = make_party(client, writer, "supplier", "S1")
    assert party["is_related_party"] is False and party["related_note"] is None
    changes = {"is_related_party": True, "related_note": "  Director's firm "}
    response = client.patch(f"{API}/parties/{party['id']}", headers=writer, json=changes)
    assert response.status_code == 200, response.text
    assert response.json()["is_related_party"] is True
    assert response.json()["related_note"] == "Director's firm"
    actions = list(db.scalars(select(AuditEvent.action).where(AuditEvent.entity_id == party["id"])))
    assert "party.related_changed" in actions

    cleared = client.patch(f"{API}/parties/{party['id']}", headers=writer,
                           json={"is_related_party": False})  # fmt: skip
    assert cleared.json()["related_note"] is None  # a note without the flag is dropped
    assert client.patch(f"{API}/parties/{party['id']}", headers=writer,
                        json={"is_related_party": None}).status_code == 422  # fmt: skip


def test_an_explicit_null_or_blank_note_is_accepted(client, writer):
    party = make_party(client, writer, "supplier", "S1")
    for note in (None, "", "   "):
        changes = {"name": "S1 Ltd", "tax_id": None, "email": None, "phone": None,
                   "is_related_party": False, "related_note": note}  # fmt: skip
        response = client.patch(f"{API}/parties/{party['id']}", headers=writer, json=changes)
        assert response.status_code == 200, response.text
        assert response.json()["related_note"] is None
    too_long = {"is_related_party": True, "related_note": "x" * 501}
    assert client.patch(f"{API}/parties/{party['id']}", headers=writer, json=too_long
                        ).status_code == 422  # fmt: skip


def test_related_party_can_be_declared_when_created(client, writer):
    response = client.post(
        f"{API}/parties", headers=writer,
        json={"party_type": "supplier", "code": "S9", "name": "Relative Ltd",
              "is_related_party": True, "related_note": "Brother of the owner"},
    )  # fmt: skip
    assert response.status_code == 201 and response.json()["is_related_party"] is True


# ---------- approval limits ----------


def test_approval_limits_roundtrip(client, headers_for):
    admin, viewer = headers_for("admin"), headers_for("viewer")
    assert client.get(f"{API}/settings/approval-limits", headers=viewer).json() == {
        "sales": None, "purchase": None, "in": None, "out": None,
    }  # fmt: skip
    response = client.put(f"{API}/settings/approval-limits", headers=admin,
                          json={"purchase": "500000", "out": "250000.50"})  # fmt: skip
    assert response.status_code == 200, response.text
    assert response.json() == {
        "sales": None,
        "purchase": "500000.00",
        "in": None,
        "out": "250000.50",
    }
    assert (
        client.get(f"{API}/settings/approval-limits", headers=viewer).json()["purchase"]
        == "500000.00"
    )
    cleared = client.put(f"{API}/settings/approval-limits", headers=admin, json={})
    assert cleared.json()["purchase"] is None


def test_only_admins_change_limits_and_values_are_checked(client, headers_for):
    for role in ("analyst", "viewer"):
        response = client.put(f"{API}/settings/approval-limits", headers=headers_for(role),
                              json={"purchase": "1000"})  # fmt: skip
        assert response.status_code == 403
    admin = headers_for("admin")
    for bad in ({"purchase": "0"}, {"purchase": "-5"}, {"out": "abc"}):
        assert client.put(f"{API}/settings/approval-limits", headers=admin,
                          json=bad).status_code == 422  # fmt: skip


def test_changing_limits_is_audited(client, headers_for, db):
    from sqlalchemy import select

    from app.models import AuditEvent

    admin = headers_for("admin")
    client.put(f"{API}/settings/approval-limits", headers=admin, json={"purchase": "1000"})
    client.put(f"{API}/settings/approval-limits", headers=admin, json={"purchase": "1000"})  # same
    events = list(db.scalars(select(AuditEvent).where(
        AuditEvent.action == "settings.approval_limits_changed")))  # fmt: skip
    assert len(events) == 1 and events[0].details["after"] == {"purchase": "1000.00"}
