"""Small builders for invoice, payment and dashboard tests, all going through the API."""

from datetime import date

from fastapi.testclient import TestClient

from app.api.deps import today
from app.main import app


def set_today(day: date) -> None:
    """Fix the date that overdue and ageing are measured against (reset by the client fixture)."""
    app.dependency_overrides[today] = lambda: day


def make_party(client: TestClient, headers: dict, party_type: str, code: str) -> dict:
    response = client.post(
        "/api/v1/parties",
        json={"party_type": party_type, "code": code, "name": f"{code} Ltd"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def invoice_body(party_id: int, **overrides) -> dict:
    body = {
        "invoice_type": "sales",
        "party_id": party_id,
        "invoice_number": "INV-1",
        "invoice_date": "2026-03-01",
        "due_date": "2026-03-31",
        "tax_pct": "18",
        "items": [{"description": "Copper wire", "quantity": "2", "unit_price": "500.00"}],
    }
    return body | overrides


def make_invoice(client: TestClient, headers: dict, party_id: int, **overrides) -> dict:
    response = client.post(
        "/api/v1/invoices", json=invoice_body(party_id, **overrides), headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()["invoice"]


def make_payment(
    client: TestClient,
    headers: dict,
    party_id: int,
    amount: str,
    allocations: list[tuple[int, str]] = (),
    **overrides,
) -> dict:
    body = {
        "direction": "in",
        "party_id": party_id,
        "payment_date": "2026-03-10",
        "amount": amount,
        "method": "bank",
        "allocations": [{"invoice_id": i, "amount": a} for i, a in allocations],
    } | overrides
    response = client.post("/api/v1/payments", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["payment"]


def stored_explanation(db, company_id: int, alert_id: int) -> int:
    """An explanation row in ai_outputs, as if the AI had written one; returns its id."""
    from app.models import AiOutput

    row = AiOutput(
        company_id=company_id, kind="explanation", subject_type="alert", subject_id=alert_id,
        prompt_version="test", model="fake-model", input_hash="x",
        output={"summary": "cached text", "points": [], "caveats": []},
        validation={"attempts": []}, used_fallback=False, called_model=True,
    )  # fmt: skip
    db.add(row)
    db.flush()
    return row.id
