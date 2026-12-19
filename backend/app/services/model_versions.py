"""Versions of a company's detection parts: what is in use, what is offered, and switching.

The unsupervised detectors are refitted in every run; their version changes when their parameters
or code do, and takes effect by itself. Weights and models learned from closed cases start as
candidates and need an admin. A candidate that did worse than the version in use, on cases closed
after its training, cannot be switched on. Going back to an earlier version is always allowed.
"""

from dataclasses import asdict
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.ml.anomaly import INVOICE_FEATURES
from app.ml.params import CODE_VERSION, STANDARD_WEIGHTS, DetectionParams
from app.models import MlModel, User
from app.services import audit

LEARNED_KINDS = ("aggregator", "supervised")


class ModelError(Exception):
    """The switch is not allowed; the message says why (HTTP 409)."""


def versions(db: Session, company_id: int) -> list[MlModel]:
    """Newest first."""
    return list(
        db.scalars(
            select(MlModel).where(MlModel.company_id == company_id).order_by(MlModel.id.desc())
        )
    )


def active(db: Session, company_id: int) -> dict[str, MlModel]:
    rows = db.scalars(
        select(MlModel).where(MlModel.company_id == company_id, MlModel.status == "active")
    )
    return {row.kind: row for row in rows}


def add_version(
    db: Session,
    company_id: int,
    kind: str,
    params: dict,
    features: list[str],
    metrics: dict | None = None,
    train_from: datetime | None = None,
    train_to: datetime | None = None,
    user_id: int | None = None,
) -> MlModel:
    """A new candidate. Only runs create versions, and a company has one run at a time. A newer
    candidate takes the place of one that was never switched on."""
    db.execute(
        update(MlModel)
        .where(
            MlModel.company_id == company_id, MlModel.kind == kind, MlModel.status == "candidate"
        )
        .values(status="retired")
    )
    last = db.scalar(
        select(func.max(MlModel.version)).where(
            MlModel.company_id == company_id, MlModel.kind == kind
        )
    )
    row = MlModel(
        company_id=company_id,
        kind=kind,
        version=(last or 0) + 1,
        status="candidate",
        params=params,
        features=features,
        metrics=metrics or {},
        train_from=train_from,
        train_to=train_to,
        code_version=CODE_VERSION,
        created_by=user_id,
    )
    db.add(row)
    db.flush()
    return row


def _switch(db: Session, row: MlModel, user: User | None) -> None:
    """Make `row` the active version of its kind. The old one steps down first: the database
    allows one active version."""
    current = db.scalar(
        select(MlModel)
        .where(
            MlModel.company_id == row.company_id,
            MlModel.kind == row.kind,
            MlModel.status == "active",
        )
        .with_for_update()
    )
    if current is not None:
        current.status = "retired"
        db.flush()
    row.status = "active"
    row.activated_at = func.clock_timestamp()
    row.activated_by = user.id if user else None
    db.flush()
    audit.record(
        db, row.company_id, user, "model.activated", audit.ML_MODEL, row.id, kind=row.kind,
        version=row.version, replaced=current.version if current else None,
    )  # fmt: skip


def standard_aggregator() -> dict:
    return {"method": "noisy_or", "source": "standard", "weights": dict(STANDARD_WEIGHTS)}


def ensure_current(db: Session, company_id: int, params: DetectionParams) -> dict[str, MlModel]:
    """The active versions, after adding the standard ones a company lacks or that the code has
    changed since. Weights learned from the company's own cases are never replaced here."""
    found = active(db, company_id)
    wanted = {
        "isolation_forest": (asdict(params.model), INVOICE_FEATURES),
        "statistical": (asdict(params.stat), []),
        "aggregator": (standard_aggregator(), []),
    }
    for kind, (settings, features) in wanted.items():
        current = found.get(kind)
        if current is not None:
            learned = kind == "aggregator" and current.params.get("source") != "standard"
            same = current.params == settings and current.code_version == CODE_VERSION
            if learned or same:
                continue
        row = add_version(db, company_id, kind, settings, features)
        _switch(db, row, None)
        found[kind] = row
    return found


def _get(db: Session, company_id: int, model_id: int) -> MlModel | None:
    return db.scalar(
        select(MlModel)
        .where(MlModel.company_id == company_id, MlModel.id == model_id)
        .with_for_update()
    )


def may_activate(row: MlModel) -> bool:
    """Any version that was in use before, or the newest candidate if it was not worse."""
    if row.kind not in LEARNED_KINDS or row.status == "active":
        return False
    return row.activated_at is not None or (
        row.status == "candidate" and bool(row.metrics.get("not_worse"))
    )


def activate(db: Session, company_id: int, model_id: int, user: User) -> MlModel | None:
    """Put a learned version into use, or go back to an earlier one. None if there is no such
    version in the company."""
    row = _get(db, company_id, model_id)
    if row is None:
        return None
    if row.kind not in LEARNED_KINDS:
        raise ModelError("This detector is updated by itself; there is nothing to switch")
    if row.status == "active":
        return row
    if not may_activate(row):
        raise ModelError(
            "It did worse than the version in use on the newest closed cases"
            if row.status == "candidate"
            else "A newer version has taken its place"
        )
    _switch(db, row, user)
    return row


def switch_off(db: Session, company_id: int, model_id: int, user: User) -> MlModel | None:
    """Stop using the learned model; scores come from the signal weights again."""
    row = _get(db, company_id, model_id)
    if row is None:
        return None
    if row.kind != "supervised":
        raise ModelError("Only the model learned from closed cases can be switched off")
    if row.status != "active":
        raise ModelError("This version is not in use")
    row.status = "retired"
    db.flush()
    audit.record(
        db, company_id, user, "model.switched_off", audit.ML_MODEL, row.id, kind=row.kind,
        version=row.version,
    )  # fmt: skip
    return row
