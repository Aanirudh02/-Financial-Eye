from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import session_factory
from app.main import app
from app.ml import rules
from app.ml.frames import Frames
from app.ml.params import DetectionParams, RuleParams
from app.ml.runner import detect
from app.ml.scoring import combine, level_for
from app.ml.signals import Signal
from app.models import Alert, AlertNote, AlertSignal, Company, DetectionRun, User
from scripts.evaluate_detection import evaluate
from tests.detection_data import import_generated
from tests.helpers import make_invoice, make_party, make_payment, stored_explanation

URL = "/api/v1/detection/runs"
START = date(2026, 1, 1)


@pytest.fixture
def writer(headers_for) -> dict:
    return headers_for("analyst")


@pytest.fixture
def background_uses_test_session(db: Session):
    """Background runs normally open their own session; here they share the test's, so their
    work is visible to the test and rolled back afterwards."""
    app.dependency_overrides[session_factory] = lambda: lambda: nullcontext(db)


# ---------- scoring ----------


def signal(code: str, points: int, source: str = "rule") -> Signal:
    return Signal("invoice", 1, code, source, points, code)


def test_independent_reasons_add_up():
    """1 - (1 - p1)(1 - p2)...: more reasons, a higher score, never above 100."""
    assert combine([signal("A", 60)]) == 60
    assert combine([signal("A", 60), signal("B", 45), signal("C", 45)]) == 88
    assert combine([signal("A", 97)] * 5) == 100


def test_model_only_flag_is_never_high():
    assert combine([signal("ML", 70, "ml")]) == 70
    assert combine([signal("ML", 70, "ml"), signal("ML2", 70, "ml")]) == 74
    assert combine([signal("ML", 70, "ml"), signal("A", 45)]) == 84  # a rule agrees


def test_levels():
    assert [level_for(s) for s in (100, 75, 74, 50, 49, 25, 24)] == [
        "high", "high", "medium", "medium", "low", "low", None,
    ]  # fmt: skip


# ---------- rules on hand-made frames ----------


def invoice_frame(rows: list[dict]) -> Frames:
    defaults = {
        "invoice_type": "sales", "party_id": 1, "party_code": "C1", "party_name": "C1 Ltd",
        "number_key": "", "discount_pct": 0.0, "discount_amount": 0.0, "subtotal": 0.0,
    }  # fmt: skip
    frame = pd.DataFrame([defaults | {"id": i + 1, **row} for i, row in enumerate(rows)])
    frame["ref_code"] = [f"SI-{i:06d}" for i in frame["id"]]
    frame["invoice_number"] = frame["number_key"]
    frame["invoice_date"] = pd.to_datetime(frame["invoice_date"])
    frame["due_date"] = frame["invoice_date"] + pd.Timedelta(days=30)
    frame["total_paise"] = (frame["total"] * 100).round().astype("int64")
    frame = frame.sort_values(["invoice_date", "id"]).reset_index(drop=True)
    return Frames(invoices=frame, items=pd.DataFrame(), payments=pd.DataFrame())


def day(n: int) -> str:
    return str(START + timedelta(days=n))


def test_exact_duplicate_flags_the_later_copy():
    frames = invoice_frame(
        [
            {"number_key": "INV1", "invoice_date": day(0), "total": 100.0},
            {"number_key": "INV1", "invoice_date": day(5), "total": 100.0},
            {"number_key": "INV1", "invoice_date": day(6), "total": 101.0},  # another total
        ]
    )
    found = list(rules.duplicate_invoices_exact(frames, RuleParams()))
    assert [(s.entity_id, s.evidence["related"]) for s in found] == [(2, ["SI-000001"])]


def test_near_duplicate_needs_a_different_number_within_the_window():
    frames = invoice_frame(
        [
            {"number_key": "A1", "invoice_date": day(0), "total": 500.0},
            {"number_key": "A2", "invoice_date": day(7), "total": 500.0},  # 7 days: flagged
            {"number_key": "A3", "invoice_date": day(30), "total": 500.0},  # a month later: rent
        ]
    )
    found = list(rules.duplicate_invoices_near(frames, RuleParams()))
    assert [s.entity_id for s in found] == [2]


def test_amount_outlier_needs_history_and_a_large_multiple():
    history = [{"invoice_date": day(i), "total": 1000.0 + 10 * i} for i in range(8)]
    big = {"invoice_date": day(20), "total": 5000.0}
    modest = {"invoice_date": day(21), "total": 2500.0}  # far out, but only about 2.4x
    found = list(rules.amount_outliers(invoice_frame([*history, big, modest]), RuleParams()))
    assert [s.entity_id for s in found] == [9]
    assert found[0].evidence["history_count"] == 8

    too_little = list(rules.amount_outliers(invoice_frame([*history[:7], big]), RuleParams()))
    assert too_little == []


def test_discount_falls_back_to_all_parties_without_history():
    rows = [
        {"party_id": 2, "party_code": "C2", "invoice_date": day(i), "total": 100.0,
         "discount_pct": 2.0}
        for i in range(6)
    ]  # fmt: skip
    rows.append({"party_id": 1, "invoice_date": day(10), "total": 100.0, "discount_pct": 40.0})
    found = list(rules.unusual_discounts(invoice_frame(rows), RuleParams()))
    assert len(found) == 1 and found[0].evidence["baseline"] == "all parties"


def test_burst_needs_history_and_a_high_count():
    steady = [{"invoice_date": day(7 * i), "total": 100.0} for i in range(10)]
    burst = [{"invoice_date": day(80 + i % 5), "total": 100.0} for i in range(7)]
    found = list(rules.frequency_bursts(invoice_frame(steady + burst), RuleParams()))
    assert len(found) == 7
    assert all(s.evidence["count"] == 7 for s in found)

    small = [{"invoice_date": day(80 + i), "total": 100.0} for i in range(5)]
    assert list(rules.frequency_bursts(invoice_frame(steady + small), RuleParams())) == []


def test_robust_z_handles_zero_spread():
    z, median, mad = rules.robust_z(10.0, np.array([5.0, 5.0, 5.0]))
    assert z is None and median == 5.0 and mad == 0.0


# ---------- runs through the API ----------


def test_run_flags_duplicates_and_keeps_review_data(
    client, writer, db: Session, background_uses_test_session
):
    customer = make_party(client, writer, "customer", "C1")
    first = make_invoice(client, writer, customer["id"], invoice_number="INV-9")
    copy = make_invoice(client, writer, customer["id"], invoice_number="inv 9")
    make_payment(client, writer, customer["id"], "100.00", external_reference="UTR1")
    twice = make_payment(client, writer, customer["id"], "100.00", external_reference="utr-1",
                         payment_date="2026-03-15")  # fmt: skip

    response = client.post(URL, headers=writer)
    assert response.status_code == 202, response.text
    run = client.get(f"{URL}/{response.json()['id']}", headers=writer).json()
    assert run["status"] == "done", run["error"]
    assert run["alerts_raised"] == 2
    assert run["summary"]["signals_by_code"] == {"DUP_INVOICE_EXACT": 1, "DUP_PAYMENT_REF": 1}
    assert run["params"]["rules"]["outlier_z"] == 3.5  # the thresholds used are stored

    alerts = {(a.entity_type, a.entity_id): a for a in db.scalars(select(Alert))}
    invoice_alert = alerts[("invoice", copy["id"])]
    assert ("invoice", first["id"]) not in alerts  # the original is not flagged
    assert invoice_alert.risk_score == 94 and invoice_alert.risk_level == "high"
    assert ("payment", twice["id"]) in alerts
    signal_row = db.scalar(select(AlertSignal).where(AlertSignal.alert_id == invoice_alert.id))
    assert signal_row.evidence["related"] == [first["ref_code"]]

    # a reviewer's decision, note and explanation survive the next run when nothing changed
    invoice_alert.status = "false_alarm"
    invoice_alert.closed_at = datetime.now(UTC)
    cached = stored_explanation(db, invoice_alert.company_id, invoice_alert.id)
    invoice_alert.explanation_id = cached
    reviewer = db.scalar(select(User))
    db.add(AlertNote(company_id=invoice_alert.company_id, alert_id=invoice_alert.id,
                     user_id=reviewer.id, note="checked"))  # fmt: skip
    db.flush()
    second = client.post(URL, headers=writer)
    assert second.status_code == 202
    db.expire_all()
    again = db.get(Alert, invoice_alert.id)
    assert again.status == "false_alarm"
    assert again.explanation_id == cached
    assert again.last_run_id == second.json()["id"]
    assert db.scalar(select(AlertNote).where(AlertNote.alert_id == again.id)).note == "checked"

    # a record no longer flagged stays, inactive, with its review history
    client.post(f"/api/v1/invoices/{copy['id']}/cancel", headers=writer)
    client.post(URL, headers=writer)
    db.expire_all()
    gone = db.get(Alert, invoice_alert.id)
    assert gone.is_active is False and gone.status == "false_alarm"


def test_changed_signals_clear_the_cached_explanation(db: Session, company: Company):
    from app.ml.runner import _store
    from app.ml.scoring import Scored

    runs = []
    for _ in range(3):
        run = DetectionRun(company_id=company.id, status="running", params={})
        db.add(run)
        db.flush()
        runs.append(run.id)
    duplicate = signal("DUP_INVOICE_EXACT", 85)
    burst = signal("FREQ_BURST", 45)

    _store(db, company.id, runs[0], [Scored("invoice", 1, 85, "high", [duplicate])])
    alert = db.scalar(select(Alert).where(Alert.entity_id == 1))
    alert.explanation_id = stored_explanation(db, company.id, alert.id)
    _store(db, company.id, runs[1], [Scored("invoice", 1, 85, "high", [duplicate])])
    assert alert.explanation_id is not None  # same reasons: the explanation still fits
    _store(db, company.id, runs[2], [Scored("invoice", 1, 95, "high", [duplicate, burst])])
    assert alert.explanation_id is None and alert.risk_score == 95
    codes = db.scalars(select(AlertSignal.code).where(AlertSignal.alert_id == alert.id)).all()
    assert sorted(codes) == ["DUP_INVOICE_EXACT", "FREQ_BURST"]


def test_only_one_run_at_a_time(client, writer, db: Session, company: Company):
    db.add(DetectionRun(company_id=company.id, status="running", params={}))
    db.flush()
    response = client.post(URL, headers=writer)
    assert response.status_code == 409
    assert "still running" in response.json()["detail"]


def test_a_stale_run_does_not_block(client, writer, db: Session, company: Company,
                                    background_uses_test_session):  # fmt: skip
    from datetime import UTC, datetime

    stale = DetectionRun(company_id=company.id, status="running", params={},
                         started_at=datetime.now(UTC) - timedelta(hours=2))  # fmt: skip
    db.add(stale)
    db.flush()
    response = client.post(URL, headers=writer)
    assert response.status_code == 202
    db.refresh(stale)
    assert stale.status == "failed" and "restarted" in stale.error


def test_failed_run_is_recorded(client, writer, db: Session, background_uses_test_session,
                                monkeypatch):  # fmt: skip
    def broken(*args, **kwargs):
        raise RuntimeError("model exploded")

    monkeypatch.setattr("app.ml.runner.detect", broken)
    run_id = client.post(URL, headers=writer).json()["id"]
    run = client.get(f"{URL}/{run_id}", headers=writer).json()
    assert run["status"] == "failed"
    assert "model exploded" in run["error"]


def test_permissions_and_history(client, headers_for, background_uses_test_session):
    viewer = headers_for("viewer")
    assert client.post(URL, headers=viewer).status_code == 403
    assert client.get(URL, headers=viewer).json()["total"] == 0
    client.post(URL, headers=headers_for("analyst"))
    runs = client.get(URL, headers=viewer).json()
    assert runs["total"] == 1 and runs["items"][0]["status"] == "done"
    assert client.get(f"{URL}/999999", headers=viewer).status_code == 404


def test_empty_database_runs_cleanly(client, writer, background_uses_test_session):
    run_id = client.post(URL, headers=writer).json()["id"]
    run = client.get(f"{URL}/{run_id}", headers=writer).json()
    assert run["status"] == "done" and run["alerts_raised"] == 0


def test_dashboard_counts_open_flags(client, writer, db: Session, background_uses_test_session):
    customer = make_party(client, writer, "customer", "C1")
    make_invoice(client, writer, customer["id"], invoice_number="D-1")
    make_invoice(client, writer, customer["id"], invoice_number="D-1")
    client.post(URL, headers=writer)
    summary = client.get("/api/v1/dashboard/summary", headers=writer).json()
    assert summary["open_flags"] == 1
    party = client.get(f"/api/v1/parties/{customer['id']}/summary", headers=writer).json()
    assert party["open_flags"] == 1


# ---------- evaluation on generated data ----------


@pytest.mark.parametrize("seed", [42, 7])
def test_planted_problems_are_found(
    client, writer, headers_for, db: Session, company: Company, tmp_path, seed
):
    """Success criterion 3: every planted duplicate is flagged. The other numbers guard against
    regressions; they test the pipeline on planted patterns, not real-world accuracy."""
    answers = import_generated(client, writer, seed, tmp_path, admin=headers_for("admin"))
    run = DetectionRun(company_id=company.id, status="running", params={})
    db.add(run)
    db.flush()
    detect(db, company.id, run.id, DetectionParams())
    report = evaluate(db, company.id, answers)

    assert report.unmatched_labels == 0
    for kind in ("dup_invoice_exact", "dup_invoice_near", "dup_payment_ref", "dup_payment_near"):
        caught, total = report.recall_by_type[kind]
        assert caught == total, f"{kind}: {caught} of {total}"
    # Phase 8: every pattern is found by its own rule (behaviour shifts are counted by party)
    for kind, (caught, total) in report.own_rule_recall.items():
        assert caught == total, f"{kind}: {caught} of {total}"
    assert set(report.own_rule_recall) == {
        "near_approval_limit", "supplier_price_high", "related_party",
        "behaviour_shift", "payment_burst", "purchase_unusual",
    }  # fmt: skip
    caught = sum(c for c, _ in report.recall_by_type.values())
    total = sum(t for _, t in report.recall_by_type.values())
    assert caught / total >= 0.95
    assert report.precision_top_n >= 0.85
    assert report.high_precision >= 0.85

    # every alert has a score, a level and at least one reason (success criterion 4)
    for alert in db.scalars(select(Alert)):
        assert alert.risk_level in ("high", "medium", "low")
        assert db.scalar(select(AlertSignal).where(AlertSignal.alert_id == alert.id))


def test_a_medium_company_finds_its_planted_patterns(
    client, writer, headers_for, db: Session, company: Company, tmp_path
):
    """Twelve months of books are enough for every pattern, including a shift in invoice size."""
    answers = import_generated(
        client, writer, 42, tmp_path, size="medium", admin=headers_for("admin")
    )
    run = DetectionRun(company_id=company.id, status="running", params={})
    db.add(run)
    db.flush()
    detect(db, company.id, run.id, DetectionParams())
    report = evaluate(db, company.id, answers)
    assert report.own_rule_recall
    for kind, (caught, total) in report.own_rule_recall.items():
        assert caught == total, f"{kind}: {caught} of {total}"


def test_a_tiny_company_uses_rules_and_statistics_and_still_finds_duplicates(
    client, writer, db: Session, company: Company, tmp_path
):
    """Below the Isolation Forest's minimum group size it is skipped (the run summary says so);
    the rules and the statistical detector always run. Nothing is borrowed from other companies."""
    answers = import_generated(client, writer, 42, tmp_path, size="tiny")
    run = DetectionRun(company_id=company.id, status="running", params={})
    db.add(run)
    db.flush()
    summary = detect(db, company.id, run.id, DetectionParams())
    assert set(summary["model_scored"].values()) == {0}
    assert "ML_ANOMALY" not in summary["signals_by_code"]
    assert summary["records_scored"] < 200
    report = evaluate(db, company.id, answers)
    for kind in ("dup_invoice_exact", "dup_invoice_near", "dup_payment_ref", "dup_payment_near"):
        caught, total = report.recall_by_type[kind]
        assert caught == total, f"{kind}: {caught} of {total}"


def test_amounts_compare_exactly(client, writer, db: Session, background_uses_test_session):
    """Totals that differ by one paisa are not duplicates."""
    customer = make_party(client, writer, "customer", "C1")
    make_invoice(client, writer, customer["id"], invoice_number="P-1",
                 items=[{"description": "x", "quantity": "1", "unit_price": "100.10"}])  # fmt: skip
    make_invoice(client, writer, customer["id"], invoice_number="P-1",
                 items=[{"description": "x", "quantity": "1", "unit_price": "100.11"}])  # fmt: skip
    client.post(URL, headers=writer)
    assert db.scalar(select(Alert)) is None


def test_payments_without_a_reference_do_not_break_a_run(
    client, writer, db: Session, background_uses_test_session
):
    """A missing reference loads as NaN once another payment has one. It is no duplicate either."""
    customer = make_party(client, writer, "customer", "C1")
    for reference, day in (("UTR1", "2026-01-05"), (None, "2026-03-05"), (None, "2026-06-05")):
        make_payment(client, writer, customer["id"], "500.00", external_reference=reference,
                     payment_date=day)  # fmt: skip
    client.post(URL, headers=writer)
    run = db.scalar(select(DetectionRun))
    assert (run.status, run.error) == ("done", None)
    assert db.scalar(select(Alert)) is None
