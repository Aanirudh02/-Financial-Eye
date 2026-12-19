"""Detection runs: start one, execute it in the background, and store the alerts.

Everything is per company: one run at a time per company, and a run reads and writes only its
company's records (the background session is scoped to that company, so row-level security
agrees). A run fits the unsupervised models on the current data and scores it; the versions it
used are recorded (app/services/model_versions.py). With `params.train` it first learns new
candidate versions from the closed cases. Alerts are upserted: a new run updates score and
signals but never a reviewer's status or notes. The cached explanation is cleared only when the
signals change. Records a run no longer flags stay as inactive alerts, so their review history
is kept.
"""

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.db.session import scope_session
from app.ml import supervised
from app.ml.detectors import assess
from app.ml.frames import load
from app.ml.params import DetectionParams
from app.ml.scoring import LEARNED, Scored, level_for, reweigh, score_all
from app.ml.signals import Signal
from app.ml.training import train
from app.models import Alert, AlertSignal, DetectionRun
from app.services import audit, model_versions

log = logging.getLogger(__name__)

SessionFactory = Callable[[], AbstractContextManager[Session]]
# any fixed number: with the company id, makes concurrent "start a run" requests of one company wait
START_LOCK = 4_817_002
# clock_timestamp(), not now(): now() is when the transaction began, which would make every run
# look instant
# a run still "running" after this long died with its server; it no longer blocks new runs
STALE_AFTER = timedelta(minutes=30)


class RunInProgress(Exception):
    def __init__(self, run: DetectionRun):
        self.run = run
        super().__init__(f"Detection run #{run.id} is still running")


def start_run(db: Session, company_id: int, params: DetectionParams) -> DetectionRun:
    """Record a new run as running, or raise RunInProgress. The caller commits."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(:key, CAST(:company AS integer))"),
        {"key": START_LOCK, "company": company_id},
    )
    running = db.scalar(
        select(DetectionRun).where(
            DetectionRun.company_id == company_id, DetectionRun.status == "running"
        )
    )
    if running is not None:
        if datetime.now(UTC) - running.started_at < STALE_AFTER:
            raise RunInProgress(running)
        running.status = "failed"
        running.finished_at = func.clock_timestamp()
        running.error = "stopped responding (the server probably restarted)"
    run = DetectionRun(company_id=company_id, status="running", params=params.as_dict())
    db.add(run)
    db.flush()
    db.refresh(run)
    return run


def execute_run(
    session_factory: SessionFactory, company_id: int, run_id: int, params: DetectionParams
) -> None:
    """The background part. Never raises: a failure is recorded on the run."""
    try:
        with session_factory() as db:
            scope_session(db, [company_id])
            summary = detect(db, company_id, run_id, params)
            run = db.get(DetectionRun, run_id)
            run.status = "done"
            run.finished_at = func.clock_timestamp()
            run.records_scored = summary["records_scored"]
            run.alerts_raised = summary["alerts_raised"]
            run.model_versions = summary.pop("model_versions")
            run.params = {**params.as_dict(), "summary": summary}
            audit.record(
                db, company_id, None, "detection.finished", audit.DETECTION_RUN, run_id,
                records_scored=summary["records_scored"], alerts_raised=summary["alerts_raised"],
                by_level=summary["by_level"],
            )  # fmt: skip
            db.commit()
    except Exception as error:  # recorded, so the page can say what went wrong
        log.exception("detection run %s failed", run_id)
        with session_factory() as db:
            db.rollback()
            scope_session(db, [company_id])
            run = db.get(DetectionRun, run_id)
            if run is not None:
                run.status = "failed"
                run.finished_at = func.clock_timestamp()
                run.error = f"{type(error).__name__}: {error}"[:500]
                audit.record(
                    db, company_id, None, "detection.failed", audit.DETECTION_RUN, run_id,
                    error=run.error,
                )  # fmt: skip
                db.commit()


def detect(db: Session, company_id: int, run_id: int, params: DetectionParams) -> dict:
    in_use = model_versions.ensure_current(db, company_id, params)
    training = train(db, company_id, params, in_use) if params.train else None
    found = assess(load(db, company_id), params)
    signals = reweigh(found.signals, in_use["aggregator"].params["weights"])
    scored = score_all(signals)
    if learned := in_use.get("supervised"):
        model = supervised.LearnedModel.from_dict(learned.params, learned.features)
        if model is None:  # trained by older code: the weights decide until it is retrained
            del in_use["supervised"]
        else:
            by_record = {(s.entity_type, s.entity_id): s.signals for s in scored}
            scored = _ranked(scored, supervised.rank(model, learned.version, by_record, found))
    scored = [s for s in scored if s.risk_level is not None]
    _store(db, company_id, run_id, scored)

    levels = {"high": 0, "medium": 0, "low": 0}
    for record in scored:
        levels[record.risk_level] += 1
    by_code: dict[str, int] = {}
    for signal in signals:
        by_code[signal.code] = by_code.get(signal.code, 0) + 1
    return {
        "records_scored": len(found.features),
        "alerts_raised": len(scored),
        "by_level": levels,
        "signals_by_code": dict(sorted(by_code.items())),
        "model_scored": found.model_scored,
        "training": training,
        "model_versions": {
            kind: {"id": row.id, "version": row.version} for kind, row in sorted(in_use.items())
        },
    }


def _ranked(
    scored: list[Scored], ranks: dict[tuple[str, int], tuple[int, Signal]]
) -> list[Scored]:
    """The learned model's scores in place of the combined weights, with its reasons added."""
    out = []
    for record in scored:
        score, entry = ranks[(record.entity_type, record.entity_id)]
        signals = [*record.signals, entry]
        level = level_for(score)
        out.append(replace(record, risk_score=score, risk_level=level, signals=signals))
    return out


def _signature(signals) -> list[tuple]:
    """What a cached explanation was about: the reasons, not how a model ranks them."""
    return sorted((s.code, s.source, s.points, s.message) for s in signals if s.code != LEARNED)


def _store(db: Session, company_id: int, run_id: int, scored: list[Scored]) -> None:
    existing = {
        (alert.entity_type, alert.entity_id): alert
        for alert in db.scalars(
            select(Alert).where(Alert.company_id == company_id).with_for_update()
        )
    }
    old_signals: dict[int, list[AlertSignal]] = {}
    for signal in db.scalars(select(AlertSignal).where(AlertSignal.company_id == company_id)):
        old_signals.setdefault(signal.alert_id, []).append(signal)

    flagged: set[int] = set()
    for record in scored:
        alert = existing.get((record.entity_type, record.entity_id))
        if alert is None:
            alert = Alert(
                company_id=company_id,
                entity_type=record.entity_type,
                entity_id=record.entity_id,
                status="open",
                risk_score=record.risk_score,
                risk_level=record.risk_level,
                last_run_id=run_id,
            )
            db.add(alert)
            db.flush()
        else:
            previous = old_signals.get(alert.id, [])
            if _signature(previous) != _signature(record.signals):
                alert.explanation_id = None  # the cached explanation described other reasons
            for signal in previous:
                db.delete(signal)
            alert.risk_score = record.risk_score
            alert.risk_level = record.risk_level
            alert.last_run_id = run_id
            alert.is_active = True
        flagged.add(alert.id)
        db.add_all(
            AlertSignal(
                company_id=company_id,
                alert_id=alert.id,
                code=s.code,
                source=s.source,
                points=s.points,
                message=s.message,
                evidence=s.evidence,
            )
            for s in record.signals
        )
    stale = [alert.id for alert in existing.values() if alert.id not in flagged and alert.is_active]
    if stale:
        db.execute(update(Alert).where(Alert.id.in_(stale)).values(is_active=False))
    db.flush()
