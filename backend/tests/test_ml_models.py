"""Learning from closed cases end to end: train, compare, switch on, score, explain, go back."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml import supervised
from app.ml.params import STANDARD_WEIGHTS, DetectionParams, StatParams
from app.ml.runner import detect
from app.ml.scoring import LEARNED
from app.models import Alert, AlertSignal, AuditEvent, Company, DetectionRun, Invoice, MlModel
from app.services import model_versions
from tests.detection_data import import_generated
from tests.helpers import make_invoice, make_party
from tests.test_detection import background_uses_test_session  # noqa: F401  (a fixture)

MODELS = "/api/v1/detection/models"


@pytest.fixture
def admin(headers_for) -> dict:
    return headers_for("admin")


def a_run(db: Session, company: Company, **params) -> dict:
    run = DetectionRun(company_id=company.id, status="running", params={})
    db.add(run)
    db.flush()
    summary = detect(db, company.id, run.id, DetectionParams(**params))
    run.status = "done"
    db.flush()
    return summary


def close_cases(db: Session, company: Company) -> list[Alert]:
    """A reviewer who closes every case, in a mixed order: duplicates, prices and amounts are real
    problems, the rest are false alarms. Returned in closing order."""
    real_codes = {"DUP_INVOICE_EXACT", "DUP_INVOICE_NEAR", "DUP_PAYMENT_REF", "DUP_PAYMENT_NEAR",
                  "SUPPLIER_PRICE_HIGH", "AMOUNT_OUTLIER", "DISCOUNT_UNUSUAL"}  # fmt: skip
    codes: dict[int, set[str]] = {}
    for signal in db.scalars(select(AlertSignal).where(AlertSignal.company_id == company.id)):
        codes.setdefault(signal.alert_id, set()).add(signal.code)
    alerts = list(
        db.scalars(select(Alert).where(Alert.company_id == company.id).order_by(Alert.id))
    )
    alerts = [alerts[i] for i in np.random.default_rng(0).permutation(len(alerts))]
    start = datetime(2026, 1, 1, tzinfo=UTC)
    for n, alert in enumerate(alerts):
        real = bool(codes[alert.id] & real_codes)
        alert.status = "resolved" if real else "false_alarm"
        alert.outcome = "other_issue" if real else None
        alert.closed_at = start + timedelta(hours=n)
    db.flush()
    return alerts


@pytest.fixture
def reviewed(client, headers_for, admin, db: Session, company: Company, tmp_path, monkeypatch):
    """A medium company with every alert closed, and gates low enough for its case count."""
    monkeypatch.setattr(supervised, "MIN_CASES", 60)
    monkeypatch.setattr(supervised, "MIN_REAL", 15)
    monkeypatch.setattr(supervised, "MIN_FALSE", 10)
    import_generated(client, headers_for("analyst"), 42, tmp_path, "medium", admin)
    a_run(db, company)
    return close_cases(db, company)


def test_learning_from_reviews_end_to_end(
    client, admin, headers_for, db: Session, company: Company, reviewed,
    background_uses_test_session,  # noqa: F811
):  # fmt: skip
    # a confirmed duplicate is often cancelled afterwards; it must still count as a case
    duplicate = next(
        a for a in reviewed
        if a.status == "resolved" and a.entity_type == "invoice"
    )  # fmt: skip
    db.get(Invoice, duplicate.entity_id).status = "cancelled"
    db.flush()

    response = client.post(f"{MODELS}/train", headers=admin)
    assert response.status_code == 202, response.text
    run = client.get(f"/api/v1/detection/runs/{response.json()['id']}", headers=admin).json()
    assert run["status"] == "done", run["error"]
    assert run["summary"]["training"] == {
        "aggregator": {"version": 2, "skipped": None},
        "supervised": {"version": 1, "skipped": None},
    }
    # candidates change nothing until an admin switches them on
    assert run["model_versions"] == {"aggregator": 1, "isolation_forest": 1, "statistical": 1}

    body = client.get(MODELS, headers=admin).json()
    assert body["cases"]["closed"] == len(reviewed)
    assert body["cases"]["real"] + body["cases"]["false_alarm"] == len(reviewed)
    candidates = {v["kind"]: v for v in body["versions"] if v["status"] == "candidate"}
    assert set(candidates) == {"aggregator", "supervised"}
    ranking = candidates["supervised"]
    metrics = ranking["metrics"]
    assert metrics["cases"] >= 60 and metrics["checked_on"] > 0
    assert ranking["can_activate"] and metrics["new"]["pr_auc"] > 0.8
    # learned only from cases closed before every case it was checked on
    assert metrics["cases"] + metrics["checked_on"] <= len(reviewed)
    assert ranking["train_to"] < reviewed[-metrics["checked_on"]].closed_at.isoformat()
    changed = [w for w in body["weights"] if w["candidate"] != w["standard"]]
    assert changed and all(w["closed"] >= 20 for w in changed)
    assert all(w["in_use"] == w["standard"] for w in body["weights"])

    for role in ("analyst", "viewer"):
        assert client.post(f"{MODELS}/train", headers=headers_for(role)).status_code == 403
        url = f"{MODELS}/{ranking['id']}/activate"
        assert client.post(url, headers=headers_for(role)).status_code == 403
        assert client.get(MODELS, headers=headers_for(role)).status_code == 200

    # switch it on: the next run scores with it, and says so on every alert
    activated = client.post(f"{MODELS}/{ranking['id']}/activate", headers=admin)
    assert activated.status_code == 200 and activated.json()["status"] == "active"
    summary = a_run(db, company)
    assert summary["model_versions"]["supervised"]["version"] == 1
    assert LEARNED not in summary["signals_by_code"]
    scores = check_ranked_alerts(client, db, company, admin)
    assert len(set(scores.values())) > 5

    # the review data survived, and the learned entry is not learned from
    assert client.get(MODELS, headers=admin).json()["cases"]["closed"] == len(reviewed)
    assert LEARNED not in {w["code"] for w in body["weights"]}

    off = client.post(f"{MODELS}/{ranking['id']}/switch-off", headers=admin)
    assert off.status_code == 200 and off.json()["status"] == "retired"
    assert off.json()["can_activate"]  # the way back
    a_run(db, company)
    codes = select(AlertSignal.code).where(
        AlertSignal.company_id == company.id,
        AlertSignal.alert_id.in_(select(Alert.id).where(Alert.is_active)),
    )
    assert LEARNED not in set(db.scalars(codes))

    events = db.scalars(
        select(AuditEvent.action).where(
            AuditEvent.company_id == company.id,
            AuditEvent.entity_type == "ml_model",
            AuditEvent.user_id.is_not(None),
        )
    ).all()
    assert sorted(events) == ["model.activated", "model.switched_off"]


def check_ranked_alerts(client, db: Session, company: Company, headers: dict) -> dict:
    scores = {}
    entries = select(Alert, AlertSignal).join(AlertSignal, AlertSignal.alert_id == Alert.id).where(
        Alert.company_id == company.id, Alert.is_active, AlertSignal.code == LEARNED
    )  # fmt: skip
    found = db.execute(entries).all()
    active = db.scalars(select(Alert.id).where(Alert.company_id == company.id, Alert.is_active))
    assert {a.id for a, _ in found} == set(active)
    for alert, entry in found:
        assert alert.risk_score >= 25 and entry.points == 0
        assert entry.evidence["score"] == alert.risk_score
        assert 1 <= len(entry.evidence["main_influences"]) <= 3
        scores[alert.id] = alert.risk_score
    alert = found[0][0]
    case = client.get(f"/api/v1/alerts/{alert.id}", headers=headers).json()
    assert LEARNED in {s["code"] for s in case["signals"]}
    assert case["reasons"] and LEARNED not in {r["code"] for r in case["reasons"]}
    # the explanation is about the reasons; without an AI key it is the template
    text = client.post(f"/api/v1/alerts/{alert.id}/explain", headers=headers)
    assert text.status_code == 200, text.text
    assert LEARNED not in text.text and "learned from" not in text.text
    return scores


def test_a_learned_weight_changes_the_next_runs_points(
    client, admin, db: Session, company: Company, reviewed
):
    training = a_run(db, company, train=True)["training"]
    assert training["aggregator"] == {"version": 2}
    weights = db.scalar(
        select(MlModel).where(MlModel.kind == "aggregator", MlModel.status == "candidate")
    )
    weights.metrics = {**weights.metrics, "not_worse": True}
    with db.no_autoflush:  # the app role may not store that change; only the check reads it
        model_versions.activate(db, company.id, weights.id, None)
        db.expire(weights, ["metrics"])
    code, points = next(
        (c, w) for c, w in weights.params["weights"].items()
        if w != STANDARD_WEIGHTS[c] and c not in ("ML_ANOMALY", "RELATED_PARTY")
    )  # fmt: skip
    a_run(db, company)
    stored = db.scalars(
        select(AlertSignal.points).where(AlertSignal.company_id == company.id,
                                         AlertSignal.code == code,
                                         AlertSignal.alert_id.in_(
                                             select(Alert.id).where(Alert.is_active)))
    ).all()  # fmt: skip
    assert stored and set(stored) == {points}


def test_small_companies_learn_nothing_and_are_told_why(
    client, admin, db: Session, company: Company, background_uses_test_session  # noqa: F811
):  # fmt: skip
    customer = make_party(client, admin, "customer", "C1")
    for _ in range(2):
        make_invoice(client, admin, customer["id"], invoice_number="INV-1")
    run_id = client.post(f"{MODELS}/train", headers=admin).json()["id"]
    run = client.get(f"/api/v1/detection/runs/{run_id}", headers=admin).json()
    assert run["status"] == "done", run["error"]
    training = run["summary"]["training"]
    assert "20 closed cases" in training["aggregator"]["skipped"]
    assert "300 closed cases" in training["supervised"]["skipped"]
    assert run["model_versions"] == {"aggregator": 1, "isolation_forest": 1, "statistical": 1}
    body = client.get(MODELS, headers=admin).json()
    assert body["cases"] == {"closed": 0, "real": 0, "false_alarm": 0, "needed": 375,
                             "needed_real": 50, "needed_false_alarm": 25}  # fmt: skip


def test_before_the_first_run_the_standard_weights_are_shown(client, admin):
    body = client.get(MODELS, headers=admin).json()
    assert body["versions"] == []
    assert {w["code"]: w["in_use"] for w in body["weights"]} == STANDARD_WEIGHTS


def learned(db: Session, company: Company, not_worse: bool = True, kind="supervised") -> MlModel:
    size = len(supervised.FEATURES)
    model = supervised.LearnedModel(np.zeros(size), np.ones(size), np.zeros(size), 0.0)
    side = {"pr_auc": 0.9, "pr_auc_range": [0.8, 1.0], "precision_at_k": 0.9}
    metrics = {"cases": 300, "cases_real": 100, "checked_on": 60, "checked_real": 20, "k": 30,
               "new": side, "current": side, "not_worse": not_worse}  # fmt: skip
    return model_versions.add_version(
        db, company.id, kind, model.as_dict(), supervised.FEATURES, metrics
    )


def test_switching_rules(client, admin, db: Session, company: Company):
    a_run(db, company)
    worse = learned(db, company, not_worse=False)
    response = client.post(f"{MODELS}/{worse.id}/activate", headers=admin)
    assert response.status_code == 409 and "did worse" in response.json()["detail"]

    first = learned(db, company)
    db.refresh(worse)
    assert worse.status == "retired" and (first.version, first.status) == (2, "candidate")
    second = learned(db, company)
    response = client.post(f"{MODELS}/{first.id}/activate", headers=admin)
    assert response.status_code == 409 and "newer version" in response.json()["detail"]

    assert client.post(f"{MODELS}/{second.id}/activate", headers=admin).status_code == 200
    third = learned(db, company)
    assert client.post(f"{MODELS}/{third.id}/activate", headers=admin).status_code == 200
    db.refresh(second)
    assert second.status == "retired"
    # going back is always allowed for a version that was in use
    assert client.post(f"{MODELS}/{second.id}/activate", headers=admin).status_code == 200
    response = client.post(f"{MODELS}/{third.id}/switch-off", headers=admin)
    assert response.status_code == 409 and "not in use" in response.json()["detail"]

    forest = model_versions.active(db, company.id)["isolation_forest"]
    for action in ("activate", "switch-off"):
        url = f"{MODELS}/{forest.id}/{action}"
        assert client.post(url, headers=admin).status_code == 409
        assert client.post(f"{MODELS}/999999999/{action}", headers=admin).status_code == 404


def test_a_model_trained_by_older_code_is_not_used(db: Session, company: Company):
    a_run(db, company)
    old = learned(db, company)
    model_versions.activate(db, company.id, old.id, None)
    assert a_run(db, company)["model_versions"]["supervised"]["version"] == 1
    newer = model_versions.add_version(
        db, company.id, "supervised", old.params, ["another_feature"], old.metrics
    )
    model_versions.activate(db, company.id, newer.id, None)
    assert "supervised" not in a_run(db, company)["model_versions"]


def test_changed_settings_make_a_new_version_of_a_detector(db: Session, company: Company):
    a_run(db, company)
    a_run(db, company)
    kinds = [v.kind for v in model_versions.versions(db, company.id)]
    assert sorted(kinds) == ["aggregator", "isolation_forest", "statistical"]
    changed = DetectionParams(stat=StatParams(threshold=8.0))
    found = model_versions.ensure_current(db, company.id, changed)
    assert found["statistical"].version == 2 and found["isolation_forest"].version == 1
