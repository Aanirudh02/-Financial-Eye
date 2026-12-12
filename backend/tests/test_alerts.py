"""The investigation centre: queue, case, status changes, notes, attachments and history."""

from contextlib import nullcontext
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import session_factory
from app.main import app
from app.models import Alert, AlertAttachment, AuditEvent
from app.services.attachments import MAX_FILE_BYTES, safe_name
from tests.helpers import make_invoice, make_party, make_payment

API = "/api/v1"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
PDF = b"%PDF-1.7\n%%EOF\n"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16


@pytest.fixture(autouse=True)
def background_uses_test_session(db: Session):
    app.dependency_overrides[session_factory] = lambda: lambda: nullcontext(db)


@pytest.fixture
def analyst(headers_for) -> dict:
    return headers_for("analyst")


@pytest.fixture
def case(client, analyst) -> dict:
    """A company with one flagged duplicate invoice (high risk) and one flagged duplicate
    payment. Returns ids and the headers used."""
    customer = make_party(client, analyst, "customer", "C1")
    first = make_invoice(client, analyst, customer["id"], invoice_number="INV-9")
    copy = make_invoice(client, analyst, customer["id"], invoice_number="inv 9")
    make_payment(client, analyst, customer["id"], "100.00", external_reference="UTR1")
    twice = make_payment(client, analyst, customer["id"], "100.00", external_reference="utr-1",
                         payment_date="2026-03-15")  # fmt: skip
    assert client.post(f"{API}/detection/runs", headers=analyst).status_code == 202
    alerts = client.get(f"{API}/alerts", headers=analyst).json()["items"]
    by_ref = {a["record"]["ref_code"]: a for a in alerts}
    return {
        "party": customer["id"],
        "first": first,
        "copy": copy,
        "twice": twice,
        "invoice_alert": by_ref[copy["ref_code"]]["id"],
        "payment_alert": by_ref[twice["ref_code"]]["id"],
        "headers": analyst,
    }


def patch(client, case, body: dict, alert: str = "invoice_alert", headers: dict | None = None):
    return client.patch(
        f"{API}/alerts/{case[alert]}", json=body, headers=headers or case["headers"]
    )


def history(client, case, alert: str = "invoice_alert") -> list[str]:
    detail = client.get(f"{API}/alerts/{case[alert]}", headers=case["headers"]).json()
    return [event["action"] for event in detail["history"]]


# ---------- the queue ----------


def test_queue_is_sorted_by_risk_and_filtered(client, case):
    headers = case["headers"]
    queue = client.get(f"{API}/alerts", headers=headers).json()
    assert queue["total"] == 2
    scores = [a["risk_score"] for a in queue["items"]]
    assert scores == sorted(scores, reverse=True)
    top = queue["items"][0]
    assert top["status"] == "open" and top["assignee"] is None and top["outcome"] is None
    assert top["reasons"][0]["code"].startswith("DUP_")

    def ids(**params):
        response = client.get(f"{API}/alerts", params=params, headers=headers)
        assert response.status_code == 200, response.text
        return {a["id"] for a in response.json()["items"]}

    both = {case["invoice_alert"], case["payment_alert"]}
    assert ids(type="invoice") == {case["invoice_alert"]}
    assert ids(type="payment") == {case["payment_alert"]}
    assert ids(party_id=case["party"]) == both
    assert ids(party_id=case["party"] + 999) == set()
    assert ids(code="DUP_PAYMENT_REF") == {case["payment_alert"]}
    assert ids(level="high") <= both
    assert ids(status="resolved") == set()
    assert ids(assignee="none") == both
    assert ids(assignee="me") == set()
    assert ids(q=case["copy"]["ref_code"]) == {case["invoice_alert"]}
    assert ids(date_from="2026-03-12") == {case["payment_alert"]}  # the later payment
    assert ids(date_to="2026-03-09") == {case["invoice_alert"]}
    assert ids(date_to="2026-02-28") == set()
    assert client.get(f"{API}/alerts", params={"assignee": "x"}, headers=headers).status_code == 422
    assert client.get(f"{API}/alerts", params={"sort": "nope"}, headers=headers).status_code == 422


def test_pagination(client, case):
    page = client.get(f"{API}/alerts", params={"page_size": 1, "page": 2}, headers=case["headers"])
    body = page.json()
    assert body["total"] == 2 and len(body["items"]) == 1 and body["page"] == 2


def test_alerts_a_later_run_drops_are_hidden_unless_in_review(client, case):
    headers = case["headers"]
    patch(client, case, {"status": "in_review"}, "payment_alert")
    for key in ("copy", "twice"):  # make both records unflaggable
        kind = "invoices" if key == "copy" else None
        if kind:
            client.post(f"{API}/invoices/{case[key]['id']}/cancel", headers=headers)
    client.post(f"{API}/detection/runs", headers=headers)
    visible = {a["id"] for a in client.get(f"{API}/alerts", headers=headers).json()["items"]}
    assert case["invoice_alert"] not in visible  # no longer flagged
    assert case["payment_alert"] in visible  # still flagged
    everything = client.get(f"{API}/alerts", params={"include_inactive": True}, headers=headers)
    assert case["invoice_alert"] in {a["id"] for a in everything.json()["items"]}


def test_a_case_shows_record_signals_evidence_and_related_records(client, case):
    detail = client.get(f"{API}/alerts/{case['invoice_alert']}", headers=case["headers"]).json()
    assert detail["record"]["ref_code"] == case["copy"]["ref_code"]
    assert detail["record"]["party"]["id"] == case["party"]
    assert detail["signals"][0]["evidence"]["related"] == [case["first"]["ref_code"]]
    assert [r["ref_code"] for r in detail["related"]] == [case["first"]["ref_code"]]
    assert detail["related"][0]["id"] == case["first"]["id"]
    assert detail["notes"] == [] and detail["attachments"] == [] and detail["history"] == []
    assert detail["can_edit"] is True
    assert client.get(f"{API}/alerts/999999", headers=case["headers"]).status_code == 404


def test_viewers_can_read_cases_but_not_change_them(client, case, headers_for):
    viewer = headers_for("viewer")
    detail = client.get(f"{API}/alerts/{case['invoice_alert']}", headers=viewer).json()
    assert detail["can_edit"] is False
    url = f"{API}/alerts/{case['invoice_alert']}"
    assert client.patch(url, json={"status": "in_review"}, headers=viewer).status_code == 403
    assert client.post(f"{url}/notes", json={"note": "x"}, headers=viewer).status_code == 403
    upload = client.post(f"{url}/attachments", files={"file": ("a.pdf", PDF)}, headers=viewer)
    assert upload.status_code == 403
    assert client.get(f"{API}/alerts/assignees", headers=viewer).status_code == 200


# ---------- status changes ----------


def test_review_flow_resolve_and_reopen(client, case, db: Session):
    me = client.get(f"{API}/alerts/assignees", headers=case["headers"]).json()[0]["id"]

    started = patch(client, case, {"assigned_to": me})
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["status"] == "in_review"  # assigning an open case starts the review
    assert body["assignee"]["id"] == me and body["assigned_at"]
    mine = client.get(f"{API}/alerts", params={"assignee": "me"}, headers=case["headers"]).json()
    assert [a["id"] for a in mine["items"]] == [case["invoice_alert"]]

    # closing as resolved needs an outcome
    assert patch(client, case, {"status": "resolved"}).status_code == 422
    done = patch(client, case, {"status": "resolved", "outcome": "duplicate_entry"})
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["status"] == "resolved" and body["outcome"] == "duplicate_entry"
    assert body["closed_at"] is not None
    assert history(client, case) == [
        "alert.assigned", "alert.status_changed", "alert.status_changed",
    ]  # fmt: skip
    assert "(duplicate entry)" in body["history"][-1]["summary"]

    # a closed case cannot be reassigned, and cannot jump to another closed status
    assert patch(client, case, {"assigned_to": None}).status_code == 409
    assert patch(client, case, {"status": "false_alarm", "note": "no"}).status_code == 409

    reopened = patch(client, case, {"status": "in_review"}).json()
    assert reopened["status"] == "in_review" and reopened["outcome"] is None
    assert reopened["closed_at"] is None
    row = db.get(Alert, case["invoice_alert"])
    assert row.outcome is None and row.closed_by is None


def test_false_alarm_needs_a_reason_which_is_kept_as_a_note(client, case):
    assert patch(client, case, {"status": "false_alarm"}).status_code == 422
    done = patch(client, case, {"status": "false_alarm", "note": "Rent paid twice by design"})
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["status"] == "false_alarm" and body["closed_at"]
    assert [n["note"] for n in body["notes"]] == ["Rent paid twice by design"]
    status_event = next(e for e in body["history"] if e["action"] == "alert.status_changed")
    assert status_event["details"]["reason"] == "Rent paid twice by design"
    assert patch(client, case, {"status": "false_alarm", "outcome": "other_issue",
                                "note": "x"}).status_code in (409, 422)  # fmt: skip


def test_outcome_only_belongs_to_resolving(client, case):
    assert patch(client, case, {"outcome": "pricing_error"}).status_code == 422
    wrong = patch(client, case, {"status": "in_review", "outcome": "pricing_error"})
    assert wrong.status_code == 422
    assert patch(client, case, {"status": "resolved", "outcome": "nonsense"}).status_code == 422
    assert patch(client, case, {}).status_code == 422
    assert patch(client, case, {"status": None}).status_code == 422
    assert patch(client, case, {"surprise": 1}).status_code == 422


def test_allowed_status_changes(client, case):
    assert patch(client, case, {"status": "in_review"}).status_code == 200
    assert patch(client, case, {"status": "open"}).status_code == 200  # back to the queue
    closing = patch(client, case, {"status": "resolved", "outcome": "pricing_error"})
    assert closing.status_code == 200
    # the outcome of a resolved case can be corrected
    fixed = patch(client, case, {"outcome": "other_issue"})
    assert fixed.status_code == 200 and fixed.json()["outcome"] == "other_issue"
    assert patch(client, case, {"status": "open"}).status_code == 409  # reopen goes to review
    assert "alert.outcome_changed" in history(client, case)


def test_assignee_must_be_a_member_who_can_review(client, case, headers_for, db: Session):
    viewer = headers_for("viewer")
    people = {p["email"] for p in client.get(f"{API}/alerts/assignees", headers=viewer).json()}
    assert len(people) == 1  # only the analyst, not the viewer
    me = client.get(f"{API}/auth/me", headers=viewer).json()["id"]
    assert patch(client, case, {"assigned_to": me}).status_code == 422
    assert patch(client, case, {"assigned_to": 987654}).status_code == 422
    # unassigning is fine
    assert patch(client, case, {"assigned_to": None}).status_code == 200


def test_the_database_refuses_inconsistent_alerts(db: Session, client, case):
    row = db.get(Alert, case["invoice_alert"])
    with pytest.raises(IntegrityError, match="outcome_matches_status"), db.begin_nested():
        row.status, row.closed_at = "resolved", datetime.now(UTC)  # no outcome
        db.flush()
    db.expire_all()
    row = db.get(Alert, case["invoice_alert"])
    with pytest.raises(IntegrityError, match="closed_matches_status"), db.begin_nested():
        row.status = "false_alarm"  # no closed_at
        db.flush()


# ---------- notes ----------


def test_notes(client, case):
    url = f"{API}/alerts/{case['invoice_alert']}/notes"
    made = client.post(url, json={"note": "  Called the supplier  "}, headers=case["headers"])
    assert made.status_code == 201 and made.json()["note"] == "Called the supplier"
    assert client.post(url, json={"note": "   "}, headers=case["headers"]).status_code == 422
    assert client.post(url, json={"note": "x" * 2001}, headers=case["headers"]).status_code == 422
    detail = client.get(f"{API}/alerts/{case['invoice_alert']}", headers=case["headers"]).json()
    assert [n["note"] for n in detail["notes"]] == ["Called the supplier"]
    assert detail["history"][-1]["action"] == "alert.note_added"
    queue = client.get(f"{API}/alerts", headers=case["headers"]).json()["items"]
    counts = {a["id"]: a["note_count"] for a in queue}
    assert counts[case["invoice_alert"]] == 1 and counts[case["payment_alert"]] == 0


# ---------- attachments ----------


def upload(client, case, name: str, content: bytes, content_type: str | None = None):
    file = (name, content, content_type) if content_type else (name, content)
    return client.post(
        f"{API}/alerts/{case['invoice_alert']}/attachments",
        files={"file": file},
        headers=case["headers"],
    )


def test_attachments_are_stored_and_served_only_as_downloads(client, case):
    made = upload(client, case, "Receipt 1.pdf", PDF, "text/html")  # the client's type is ignored
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["file_name"] == "Receipt 1.pdf" and body["content_type"] == "application/pdf"
    assert body["size_bytes"] == len(PDF)
    assert upload(client, case, "scan.PNG", PNG).status_code == 201
    assert upload(client, case, "photo.jpeg", JPEG).status_code == 201
    assert upload(client, case, "rows.csv", "a,b\n1,é\n".encode()).status_code == 201

    detail = client.get(f"{API}/alerts/{case['invoice_alert']}", headers=case["headers"]).json()
    assert [a["file_name"] for a in detail["attachments"]] == [
        "Receipt 1.pdf", "scan.PNG", "photo.jpeg", "rows.csv",
    ]  # fmt: skip

    download = client.get(
        f"{API}/alerts/{case['invoice_alert']}/attachments/{body['id']}", headers=case["headers"]
    )
    assert download.status_code == 200 and download.content == PDF
    assert download.headers["content-type"] == "application/octet-stream"
    assert download.headers["content-disposition"].startswith("attachment;")
    assert 'filename="Receipt 1.pdf"' in download.headers["content-disposition"]
    assert download.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in download.headers["content-security-policy"]
    assert "attachment_added" in " ".join(history(client, case))


def test_attachments_that_are_refused(client, case, db: Session):
    assert upload(client, case, "empty.pdf", b"").status_code == 422
    assert upload(client, case, "page.html", b"<script>1</script>").status_code == 422
    assert upload(client, case, "run.exe", b"MZ\x90\x00").status_code == 422
    assert upload(client, case, "noextension", PDF).status_code == 422
    # the content must be what the name says
    assert upload(client, case, "fake.pdf", b"<html><script>alert(1)</script>").status_code == 422
    assert upload(client, case, "fake.png", PDF).status_code == 422
    assert upload(client, case, "fake.csv", PNG).status_code == 422  # binary bytes
    too_big = upload(client, case, "big.pdf", b"%PDF-" + b"0" * MAX_FILE_BYTES)
    assert too_big.status_code == 413
    assert db.scalar(select(AlertAttachment.id)) is None


def test_company_storage_limit(client, case, monkeypatch):
    monkeypatch.setattr("app.services.attachments.MAX_COMPANY_BYTES", len(PDF) * 2)
    assert upload(client, case, "a.pdf", PDF).status_code == 201
    assert upload(client, case, "b.pdf", PDF).status_code == 201
    full = upload(client, case, "c.pdf", PDF)
    assert full.status_code == 422 and "100 MB" in full.json()["detail"]


def test_unknown_attachment_is_404(client, case):
    url = f"{API}/alerts/{case['invoice_alert']}/attachments/12345"
    assert client.get(url, headers=case["headers"]).status_code == 404


def test_file_names_are_made_safe():
    assert safe_name("../../etc/passwd") == "passwd"
    assert safe_name("C:\\Users\\me\\scan.pdf") == "scan.pdf"
    assert safe_name("a\r\nb\x00.pdf") == "ab.pdf"
    assert safe_name("") == "file" and safe_name(None) == "file" and safe_name("..") == "file"
    long = safe_name("x" * 300 + ".pdf")
    assert len(long) == 120 and long.endswith(".pdf")


def test_download_header_survives_odd_names(client, case):
    name = "bill (March) é.pdf"
    made = upload(client, case, name, PDF)
    assert made.status_code == 201
    response = client.get(
        f"{API}/alerts/{case['invoice_alert']}/attachments/{made.json()['id']}",
        headers=case["headers"],
    )
    disposition = response.headers["content-disposition"]
    assert "attachment;" in disposition and "UTF-8''bill%20%28March%29%20%C3%A9.pdf" in disposition
    assert "\n" not in disposition


# ---------- the audit trail ----------


def test_audit_trail_covers_alerts_invoices_payments_imports_and_runs(client, case, db: Session):
    headers = case["headers"]
    invoice = case["copy"]
    edit = {
        "party_id": case["party"], "invoice_number": "INV-9B", "invoice_date": "2026-03-01",
        "due_date": "2026-03-31", "tax_pct": "18",
        "items": [{"description": "Copper wire", "quantity": "3", "unit_price": "500.00"}],
    }  # fmt: skip
    url = f"{API}/invoices/{invoice['id']}"
    assert client.put(url, json=edit, headers=headers).status_code == 200
    # saving the same content again records nothing
    client.put(url, json=edit, headers=headers)
    assert client.post(f"{url}/cancel", headers=headers).status_code == 200
    csv = "code,name,type\nS1,Supplier One,supplier\n"
    imported = client.post(f"{API}/imports/parties", headers=headers,
                           files={"file": ("p.csv", csv.encode())})  # fmt: skip
    assert imported.status_code == 201, imported.text

    events = list(db.scalars(select(AuditEvent).order_by(AuditEvent.id)))
    actions = [(e.action, e.entity_type) for e in events]
    assert ("invoice.created", "invoice") in actions
    assert ("payment.created", "payment") in actions
    assert ("detection.started", "detection_run") in actions
    assert ("detection.finished", "detection_run") in actions
    assert ("import.finished", "import_batch") in actions
    updated = [e for e in events if e.action == "invoice.updated"]
    assert len(updated) == 1 and updated[0].entity_id == invoice["id"]
    assert updated[0].details["changes"]["invoice_number"] == ["inv 9", "INV-9B"]
    assert updated[0].details["changes"]["total"] == ["1180.00", "1770.00"]
    cancelled = [e for e in events if e.action == "invoice.cancelled"]
    assert len(cancelled) == 1 and cancelled[0].user_id is not None
    finished = next(e for e in events if e.action == "detection.finished")
    assert finished.user_id is None  # the system
    created = next(e for e in events if e.action == "payment.created")
    assert created.details["amount"] == "100.00"
    assert all(e.company_id == events[0].company_id for e in events)


def test_created_by_is_recorded_for_typed_records_only(client, case, db: Session):
    from app.models import Invoice, Payment

    assert db.get(Invoice, case["copy"]["id"]).created_by is not None
    assert db.get(Payment, case["twice"]["id"]).created_by is not None


def test_audit_trail_cannot_be_changed_by_the_app(client, case, db: Session):
    event = db.scalar(select(AuditEvent))
    assert event is not None
    for statement in (
        "UPDATE audit_events SET action = 'x'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
    ):
        with pytest.raises(DBAPIError, match="permission denied"), db.begin_nested():
            db.execute(text(statement))


# ---------- the party's history ----------


def test_party_investigation_history(client, case):
    headers = case["headers"]
    patch(client, case, {"status": "resolved", "outcome": "duplicate_entry"})
    other = make_party(client, headers, "customer", "C2")
    url = f"{API}/parties/{case['party']}/alerts"
    body = client.get(url, headers=headers).json()
    assert body["total"] == 2
    by_id = {a["id"]: a for a in body["items"]}
    assert by_id[case["invoice_alert"]]["outcome"] == "duplicate_entry"
    assert by_id[case["payment_alert"]]["status"] == "open"
    assert client.get(f"{API}/parties/{other['id']}/alerts", headers=headers).json()["total"] == 0
    assert client.get(f"{API}/parties/99999/alerts", headers=headers).status_code == 404
