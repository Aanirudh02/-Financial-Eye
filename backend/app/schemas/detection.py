from datetime import datetime
from typing import Literal

from pydantic import BaseModel

ModelKind = Literal["isolation_forest", "statistical", "aggregator", "supervised"]


class TrainingResult(BaseModel):
    """A new version's number, or why there is none."""

    version: int | None = None
    skipped: str | None = None


class DetectionSummary(BaseModel):
    by_level: dict[str, int]
    signals_by_code: dict[str, int]
    model_scored: dict[str, int]
    # only when the run was asked to learn from closed cases
    training: dict[ModelKind, TrainingResult] | None = None


class DetectionRunOut(BaseModel):
    id: int
    status: Literal["running", "done", "failed"]
    started_at: datetime
    finished_at: datetime | None
    records_scored: int
    alerts_raised: int
    error: str | None
    summary: DetectionSummary | None
    params: dict
    model_versions: dict[ModelKind, int]


class ModelCheck(BaseModel):
    """One ranking, on closed cases it did not learn from."""

    pr_auc: float
    pr_auc_range: tuple[float, float]
    precision_at_k: float


class ModelMetrics(BaseModel):
    cases: int  # learned from
    cases_real: int
    checked_on: int
    checked_real: int
    k: int
    new: ModelCheck
    current: ModelCheck  # the version in use at the time
    not_worse: bool


class ModelVersionOut(BaseModel):
    id: int
    kind: ModelKind
    version: int
    status: Literal["candidate", "active", "retired"]
    trained_at: datetime
    train_from: datetime | None
    train_to: datetime | None
    activated_at: datetime | None
    code_version: str
    metrics: ModelMetrics | None  # learned versions only
    can_activate: bool


class SignalWeight(BaseModel):
    code: str
    standard: int
    in_use: int
    candidate: int | None  # in the newest weights waiting for a decision
    closed: int  # closed cases with this signal
    real: int


class CaseCounts(BaseModel):
    """Closed cases so far, and how many the learned model needs in all."""

    closed: int
    real: int
    false_alarm: int
    needed: int
    needed_real: int
    needed_false_alarm: int


class ModelsOut(BaseModel):
    cases: CaseCounts
    weights: list[SignalWeight]
    versions: list[ModelVersionOut]
