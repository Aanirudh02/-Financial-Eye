from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class DetectionSummary(BaseModel):
    by_level: dict[str, int]
    signals_by_code: dict[str, int]
    model_scored: dict[str, int]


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
