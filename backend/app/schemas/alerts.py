"""Alerts for the investigation queue and the case page."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from app.schemas.ai import AiResult
from app.schemas.dashboard import PartySummary
from app.schemas.finance import PartyRef

AlertLevel = Literal["high", "medium", "low"]
AlertStatus = Literal["open", "in_review", "resolved", "false_alarm"]
AlertOutcome = Literal["duplicate_entry", "pricing_error", "suspected_fraud", "other_issue"]
EntityType = Literal["invoice", "payment"]


class AlertRecord(BaseModel):
    """The flagged invoice or payment, enough to recognise it in a list."""

    entity_type: EntityType
    id: int
    ref_code: str
    kind: str  # "sales invoice", "purchase invoice", "payment received", "payment made"
    party: PartyRef
    date: date
    amount: Decimal
    # invoice number, or the payment's bank / UPI reference
    number: str | None
    # the invoice's payment status, or the payment's method
    detail: str


class Reason(BaseModel):
    code: str
    source: Literal["rule", "ml"]
    points: int
    message: str


class Person(BaseModel):
    id: int
    email: str


class AlertSummary(BaseModel):
    id: int
    risk_score: int
    risk_level: AlertLevel
    status: AlertStatus
    outcome: AlertOutcome | None
    # False once a later detection run no longer flags the record
    is_active: bool
    record: AlertRecord | None  # None only if the record was removed outside the app
    reasons: list[Reason]  # strongest first
    note_count: int
    assignee: Person | None
    assigned_at: datetime | None
    closed_at: datetime | None
    created_at: datetime


class SignalOut(Reason):
    evidence: dict


class RelatedRecord(BaseModel):
    entity_type: EntityType
    id: int
    ref_code: str
    kind: str
    party: PartyRef
    date: date
    amount: Decimal
    number: str | None


class NoteOut(BaseModel):
    id: int
    note: str
    author: str
    created_at: datetime


class AttachmentOut(BaseModel):
    id: int
    file_name: str
    content_type: str
    size_bytes: int
    uploaded_by: str
    created_at: datetime


class HistoryEvent(BaseModel):
    id: int
    at: datetime
    action: str
    user: str | None  # None: the system
    summary: str
    details: dict


class AlertOut(AlertSummary):
    last_run_id: int
    signals: list[SignalOut]
    related: list[RelatedRecord]
    notes: list[NoteOut]  # oldest first
    attachments: list[AttachmentOut]
    history: list[HistoryEvent]  # oldest first
    # what the signed-in user's role allows
    can_edit: bool
    # the cached AI explanation, if one was made and the signals have not changed since
    explanation: AiResult | None = None


class CaseReport(BaseModel):
    """An investigation report. Facts and tables come from the database; only `narrative` was
    written by AI (or is the standard text)."""

    case: AlertOut
    party: PartySummary | None
    narrative: AiResult
    generated_on: date


NoteText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class AlertUpdate(BaseModel):
    """Only the fields sent are changed. `assigned_to: null` removes the assignee."""

    model_config = ConfigDict(extra="forbid")

    status: AlertStatus | None = None
    assigned_to: int | None = None
    outcome: AlertOutcome | None = None
    # the reason for a false alarm (required then); optional context otherwise
    note: NoteText | None = None

    @model_validator(mode="after")
    def something_changes(self) -> "AlertUpdate":
        if not self.model_fields_set:
            raise ValueError("send at least one field to change")
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status cannot be null")
        return self


class NoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: NoteText


class AssigneeOut(BaseModel):
    id: int
    email: str
    role: str
