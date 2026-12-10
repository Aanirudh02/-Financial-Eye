from datetime import date

import pytest

from tests.helpers import invoice_body, make_invoice, make_party, make_payment, set_today

URL = "/api/v1/invoices"


@pytest.fixture
def writer(headers_for) -> dict:
    return headers_for("analyst")


@pytest.fixture
def customer(client, writer) -> dict:
    return make_party(client, writer, "customer", "C1")


@pytest.fixture
def supplier(client, writer) -> dict:
    return make_party(client, writer, "supplier", "S1")


def test_create_computes_amounts_from_lines(client, writer, customer):
    response = client.post(
        URL,
        json=invoice_body(
            customer["id"],
            tax_pct="18",
            items=[
                {"description": "Copper wire", "quantity": "2", "unit_price": "500.00"},
                {
                    "description": "Cable ties",
                    "quantity": "10",
                    "unit_price": "12.50",
                    "discount_pct": "10",
                },
            ],
            # a client-sent total is not part of the schema at all
        ),
        headers=writer,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    invoice = body["invoice"]
    assert body["warnings"] == []
    assert invoice["ref_code"] == f"SI-{invoice['id']:06d}"
    assert invoice["subtotal"] == "1125.00"
    assert invoice["discount_amount"] == "12.50"
    assert invoice["tax_amount"] == "200.25"  # 18% of 1112.50
    assert invoice["total"] == "1312.75"
    assert invoice["tax_pct"] == "18.00"
    assert invoice["status"] == "unpaid"
    assert invoice["balance"] == "1312.75"
    assert [item["line_total"] for item in invoice["items"]] == ["1000.00", "112.50"]
    assert invoice["party"]["code"] == "C1"


def test_client_total_is_rejected(client, writer, customer):
    response = client.post(URL, json=invoice_body(customer["id"], total="5.00"), headers=writer)
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"due_date": "2026-02-01"}, "due_date is before invoice_date"),
        ({"items": []}, "at least 1"),
        ({"tax_pct": "101"}, "less than or equal to 100"),
        ({"invoice_number": "  "}, "at least 1"),
    ],
)
def test_invalid_input(client, writer, customer, overrides, fragment):
    response = client.post(URL, json=invoice_body(customer["id"], **overrides), headers=writer)
    assert response.status_code == 422
    assert fragment in response.text


def test_party_must_match_invoice_type(client, writer, customer, supplier):
    sales_to_supplier = client.post(URL, json=invoice_body(supplier["id"]), headers=writer)
    assert sales_to_supplier.status_code == 422
    assert "needs a customer" in sales_to_supplier.json()["detail"]

    missing = client.post(URL, json=invoice_body(999_999), headers=writer)
    assert missing.status_code == 422

    purchase = make_invoice(client, writer, supplier["id"], invoice_type="purchase")
    assert purchase["ref_code"].startswith("PI-")


def test_viewer_cannot_create(client, headers_for, customer):
    response = client.post(URL, json=invoice_body(customer["id"]), headers=headers_for("viewer"))
    assert response.status_code == 403


def test_duplicates_are_saved_with_warnings(client, writer, customer):
    first = make_invoice(client, writer, customer["id"], invoice_number="INV/0042")

    same_number = client.post(
        URL, json=invoice_body(customer["id"], invoice_number="inv-0042"), headers=writer
    ).json()
    assert [w["ref_code"] for w in same_number["warnings"]] == [first["ref_code"]]
    assert "same invoice number" in same_number["warnings"][0]["reason"]

    same_total = client.post(
        URL,
        json=invoice_body(customer["id"], invoice_number="INV-0099", invoice_date="2026-03-05"),
        headers=writer,
    ).json()
    reasons = [w["reason"] for w in same_total["warnings"]]
    assert len(reasons) == 2 and all("same total" in r for r in reasons)

    far_away = client.post(
        URL,
        json=invoice_body(
            customer["id"],
            invoice_number="INV-0100",
            invoice_date="2026-06-01",
            due_date="2026-06-30",
        ),
        headers=writer,
    ).json()
    assert far_away["warnings"] == []


def test_list_filters(client, writer, customer, supplier):
    set_today(date(2026, 4, 15))
    late = make_invoice(client, writer, customer["id"], invoice_number="A-1")
    make_invoice(
        client, writer, customer["id"], invoice_number="A-2", due_date="2026-05-31"
    )  # not yet due
    make_invoice(client, writer, supplier["id"], invoice_type="purchase", invoice_number="P-1")

    def refs(**query) -> list[str]:
        response = client.get(URL, params=query, headers=writer)
        assert response.status_code == 200, response.text
        return [item["invoice_number"] for item in response.json()["items"]]

    assert sorted(refs(type="sales")) == ["A-1", "A-2"]
    assert refs(type="purchase") == ["P-1"]
    assert refs(overdue="true", type="sales") == ["A-1"]
    assert refs(q="a 2") == ["A-2"]
    assert refs(q=late["ref_code"]) == ["A-1"]
    assert sorted(refs(party_id=customer["id"])) == ["A-1", "A-2"]
    assert refs(status="paid") == []
    assert refs(date_from="2026-03-02") == []

    listed = client.get(URL, params={"overdue": "true"}, headers=writer).json()["items"]
    overdue = {item["invoice_number"]: item for item in listed}
    assert overdue["A-1"]["is_overdue"] and overdue["A-1"]["days_overdue"] == 15

    bad_sort = client.get(URL, params={"sort": "party"}, headers=writer)
    assert bad_sort.status_code == 422


def test_replace_recomputes_and_keeps_type(client, writer, customer):
    invoice = make_invoice(client, writer, customer["id"])
    body = invoice_body(
        customer["id"],
        invoice_number="INV-1",
        tax_pct="5",
        items=[{"description": "Fuse box", "quantity": "1", "unit_price": "300.00"}],
    )
    del body["invoice_type"]
    response = client.put(f"{URL}/{invoice['id']}", json=body, headers=writer)
    assert response.status_code == 200, response.text
    updated = response.json()["invoice"]
    assert updated["total"] == "315.00"
    assert [item["description"] for item in updated["items"]] == ["Fuse box"]
    assert updated["ref_code"] == invoice["ref_code"]

    with_type = client.put(
        f"{URL}/{invoice['id']}", json=body | {"invoice_type": "purchase"}, headers=writer
    )
    assert with_type.status_code == 422


def test_replace_cannot_go_below_paid_or_change_party(client, writer, customer):
    other = make_party(client, writer, "customer", "C2")
    invoice = make_invoice(client, writer, customer["id"])  # total 1180.00
    make_payment(client, writer, customer["id"], "1000.00", [(invoice["id"], "1000.00")])

    body = invoice_body(
        customer["id"], items=[{"description": "Small", "quantity": "1", "unit_price": "10"}]
    )
    del body["invoice_type"]
    too_small = client.put(f"{URL}/{invoice['id']}", json=body, headers=writer)
    assert too_small.status_code == 409
    assert "already paid" in too_small.json()["detail"]

    moved = client.put(
        f"{URL}/{invoice['id']}", json=body | {"party_id": other["id"]}, headers=writer
    )
    assert moved.status_code == 409

    unchanged = client.get(f"{URL}/{invoice['id']}", headers=writer).json()
    assert unchanged["total"] == "1180.00" and unchanged["status"] == "partial"

    # raising the total keeps it partial; lowering it to exactly the paid amount makes it paid
    body["items"] = [{"description": "Exact", "quantity": "1", "unit_price": "1000"}]
    body["tax_pct"] = "0"
    exact = client.put(f"{URL}/{invoice['id']}", json=body, headers=writer).json()["invoice"]
    assert exact["status"] == "paid" and exact["balance"] == "0.00"


def test_cancel(client, writer, customer):
    paid = make_invoice(client, writer, customer["id"], invoice_number="X-1")
    make_payment(client, writer, customer["id"], "100.00", [(paid["id"], "100.00")])
    refused = client.post(f"{URL}/{paid['id']}/cancel", headers=writer)
    assert refused.status_code == 409

    invoice = make_invoice(client, writer, customer["id"], invoice_number="X-2")
    cancelled = client.post(f"{URL}/{invoice['id']}/cancel", headers=writer)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["balance"] == "0.00"

    again = client.post(f"{URL}/{invoice['id']}/cancel", headers=writer)
    assert again.status_code == 409
    body = invoice_body(customer["id"])
    del body["invoice_type"]
    edit = client.put(f"{URL}/{invoice['id']}", json=body, headers=writer)
    assert edit.status_code == 409

    payment = client.post(
        "/api/v1/payments",
        json={
            "direction": "in",
            "party_id": customer["id"],
            "payment_date": "2026-03-10",
            "amount": "50.00",
            "method": "upi",
            "allocations": [{"invoice_id": invoice["id"], "amount": "50.00"}],
        },
        headers=writer,
    )
    assert payment.status_code == 422
    assert "cancelled" in payment.json()["detail"]


def test_missing_invoice(client, writer):
    assert client.get(f"{URL}/999999", headers=writer).status_code == 404
    assert client.post(f"{URL}/999999/cancel", headers=writer).status_code == 404
