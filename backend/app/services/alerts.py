"""The investigation queue: list and read alerts, move them through review, add notes.

An alert points to an invoice or a payment through (entity_type, entity_id), without a foreign
key, so the flagged record is looked up here, always inside the alert's company.

Workflow: open -> in review -> resolved (with an outcome) or false alarm (with a reason note).
A closed case can be reopened into review. Every change is written to the audit trail in the
same transaction.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.pagination import like_pattern
from app.ml.scoring import LEARNED
from app.models import (
    CLOSED_STATUSES,
    Alert,
    AlertAttachment,
    AlertNote,
    AlertSignal,
    CompanyMember,
    Invoice,
    Payment,
    User,
)
from app.schemas.alerts import (
    AlertOut,
    AlertRecord,
    AlertSummary,
    AlertUpdate,
    AssigneeOut,
    AttachmentOut,
    HistoryEvent,
    NoteOut,
    Person,
    Reason,
    RelatedRecord,
    SignalOut,
)
from app.schemas.finance import PartyRef
from app.services import audit

WRITER_ROLES = ("admin", "analyst")

STATUS_NAMES = {
    "open": "Open",
    "in_review": "In review",
    "resolved": "Resolved",
    "false_alarm": "False alarm",
}
OUTCOME_NAMES = {
    "duplicate_entry": "duplicate entry",
    "pricing_error": "pricing error",
    "suspected_fraud": "suspected fraud",
    "other_issue": "other issue",
}
# what a reviewer may do next from each status
TRANSITIONS = {
    "open": {"in_review", "resolved", "false_alarm"},
    "in_review": {"open", "resolved", "false_alarm"},
    "resolved": {"in_review"},
    "false_alarm": {"in_review"},
}


class AlertError(Exception):
    """The request cannot be applied; the message says why (HTTP 422)."""


class AlertConflict(Exception):
    """The alert's current state forbids the change (HTTP 409)."""


# ---------- finding alerts ----------


def _invoice_join():
    return and_(
        Alert.entity_type == "invoice",
        Invoice.id == Alert.entity_id,
        Invoice.company_id == Alert.company_id,
    )


def _payment_join():
    return and_(
        Alert.entity_type == "payment",
        Payment.id == Alert.entity_id,
        Payment.company_id == Alert.company_id,
    )


RECORD_REF = func.coalesce(Invoice.ref_code, Payment.ref_code)
RECORD_PARTY = func.coalesce(Invoice.party_id, Payment.party_id)
RECORD_DATE = func.coalesce(Invoice.invoice_date, Payment.payment_date)
RECORD_AMOUNT = func.coalesce(Invoice.total, Payment.amount)

SORTABLE = {
    "risk_score": Alert.risk_score,
    "created_at": Alert.created_at,
    "date": RECORD_DATE,
    "amount": RECORD_AMOUNT,
}


@dataclass(frozen=True)
class AlertFilters:
    level: list[str] | None = None
    status: list[str] | None = None
    assignee_id: int | None = None
    unassigned: bool = False
    entity_type: str | None = None
    party_id: int | None = None
    code: str | None = None
    q: str | None = None
    # the date of the flagged invoice or payment
    date_from: date | None = None
    date_to: date | None = None
    # Alerts a later run no longer flags are hidden, unless someone is working on them.
    include_inactive: bool = False


def filtered(company_id: int, filters: AlertFilters) -> Select:
    statement = (
        select(Alert)
        .outerjoin(Invoice, _invoice_join())
        .outerjoin(Payment, _payment_join())
        .where(Alert.company_id == company_id)
    )
    if not filters.include_inactive:
        statement = statement.where(or_(Alert.is_active, Alert.status == "in_review"))
    if filters.level:
        statement = statement.where(Alert.risk_level.in_(filters.level))
    if filters.status:
        statement = statement.where(Alert.status.in_(filters.status))
    if filters.assignee_id is not None:
        statement = statement.where(Alert.assigned_to == filters.assignee_id)
    elif filters.unassigned:
        statement = statement.where(Alert.assigned_to.is_(None))
    if filters.entity_type:
        statement = statement.where(Alert.entity_type == filters.entity_type)
    if filters.party_id is not None:
        statement = statement.where(RECORD_PARTY == filters.party_id)
    if filters.code:
        statement = statement.where(
            Alert.id.in_(
                select(AlertSignal.alert_id).where(
                    AlertSignal.company_id == company_id, AlertSignal.code == filters.code
                )
            )
        )
    if filters.q and filters.q.strip():
        statement = statement.where(RECORD_REF.ilike(like_pattern(filters.q.strip()), escape="\\"))
    if filters.date_from:
        statement = statement.where(RECORD_DATE >= filters.date_from)
    if filters.date_to:
        statement = statement.where(RECORD_DATE <= filters.date_to)
    return statement


def get_alert(db: Session, company_id: int, alert_id: int, lock: bool = False) -> Alert | None:
    statement = select(Alert).where(Alert.company_id == company_id, Alert.id == alert_id)
    return db.scalar(statement.with_for_update() if lock else statement)


# ---------- the flagged records ----------


def _invoice_kind(invoice: Invoice) -> str:
    return f"{invoice.invoice_type} invoice"


def _payment_kind(payment: Payment) -> str:
    return "payment received" if payment.direction == "in" else "payment made"


def _invoice_record(invoice: Invoice) -> AlertRecord:
    return AlertRecord(
        entity_type="invoice",
        id=invoice.id,
        ref_code=invoice.ref_code,
        kind=_invoice_kind(invoice),
        party=PartyRef.model_validate(invoice.party),
        date=invoice.invoice_date,
        amount=invoice.total,
        number=invoice.invoice_number,
        detail=invoice.status,
    )


def _payment_record(payment: Payment) -> AlertRecord:
    return AlertRecord(
        entity_type="payment",
        id=payment.id,
        ref_code=payment.ref_code,
        kind=_payment_kind(payment),
        party=PartyRef.model_validate(payment.party),
        date=payment.payment_date,
        amount=payment.amount,
        number=payment.external_reference,
        detail=payment.method,
    )


def records_for(
    db: Session, company_id: int, keys: Iterable[tuple[str, int]]
) -> dict[tuple[str, int], AlertRecord]:
    """The invoices and payments behind (entity_type, id) pairs, in two queries."""
    keys = list(keys)
    invoice_ids = {entity_id for kind, entity_id in keys if kind == "invoice"}
    payment_ids = {entity_id for kind, entity_id in keys if kind == "payment"}
    found: dict[tuple[str, int], AlertRecord] = {}
    if invoice_ids:
        invoices = db.scalars(
            select(Invoice)
            .options(selectinload(Invoice.party))
            .where(Invoice.company_id == company_id, Invoice.id.in_(invoice_ids))
        )
        found.update((("invoice", i.id), _invoice_record(i)) for i in invoices)
    if payment_ids:
        payments = db.scalars(
            select(Payment)
            .options(selectinload(Payment.party))
            .where(Payment.company_id == company_id, Payment.id.in_(payment_ids))
        )
        found.update((("payment", p.id), _payment_record(p)) for p in payments)
    return found


def records_by_ref(
    db: Session, company_id: int, ref_codes: Iterable[str]
) -> dict[str, AlertRecord]:
    """Invoices and payments by reference code; unknown codes are left out."""
    codes = {code for code in ref_codes if isinstance(code, str)}
    if not codes:
        return {}
    invoices = db.scalars(
        select(Invoice)
        .options(selectinload(Invoice.party))
        .where(Invoice.company_id == company_id, Invoice.ref_code.in_(codes))
    )
    payments = db.scalars(
        select(Payment)
        .options(selectinload(Payment.party))
        .where(Payment.company_id == company_id, Payment.ref_code.in_(codes))
    )
    found = {i.ref_code: _invoice_record(i) for i in invoices}
    found.update((p.ref_code, _payment_record(p)) for p in payments)
    return found


def related_codes(signals: Iterable[AlertSignal]) -> list[str]:
    """Reference codes the signals' evidence points to, in order, without repeats."""
    codes: list[str] = []
    for signal in signals:
        for code in (signal.evidence or {}).get("related", []):
            if isinstance(code, str) and code not in codes:
                codes.append(code)
    return codes


# ---------- building the answers ----------


def _signals_by_alert(
    db: Session, company_id: int, alert_ids: list[int]
) -> dict[int, list[AlertSignal]]:
    grouped: dict[int, list[AlertSignal]] = {alert_id: [] for alert_id in alert_ids}
    if alert_ids:
        rows = db.scalars(
            select(AlertSignal)
            .where(AlertSignal.company_id == company_id, AlertSignal.alert_id.in_(alert_ids))
            .order_by(AlertSignal.points.desc(), AlertSignal.id)
        )
        for signal in rows:
            grouped[signal.alert_id].append(signal)
    return grouped


def _note_counts(db: Session, company_id: int, alert_ids: list[int]) -> dict[int, int]:
    if not alert_ids:
        return {}
    rows = db.execute(
        select(AlertNote.alert_id, func.count())
        .where(AlertNote.company_id == company_id, AlertNote.alert_id.in_(alert_ids))
        .group_by(AlertNote.alert_id)
    )
    return {alert_id: count for alert_id, count in rows}


def _emails(db: Session, user_ids: Iterable[int | None]) -> dict[int, str]:
    wanted = {i for i in user_ids if i is not None}
    if not wanted:
        return {}
    rows = db.execute(select(User.id, User.email).where(User.id.in_(wanted)))
    return {user_id: email for user_id, email in rows}


def _reason(signal: AlertSignal) -> Reason:
    return Reason(code=signal.code, source=signal.source, points=signal.points,
                  message=signal.message)  # fmt: skip


def summaries(db: Session, company_id: int, alerts: list[Alert]) -> list[AlertSummary]:
    ids = [alert.id for alert in alerts]
    signals = _signals_by_alert(db, company_id, ids)
    notes = _note_counts(db, company_id, ids)
    records = records_for(db, company_id, ((a.entity_type, a.entity_id) for a in alerts))
    emails = _emails(db, (a.assigned_to for a in alerts))
    return [
        AlertSummary(
            id=alert.id,
            risk_score=alert.risk_score,
            risk_level=alert.risk_level,
            status=alert.status,
            outcome=alert.outcome,
            is_active=alert.is_active,
            record=records.get((alert.entity_type, alert.entity_id)),
            reasons=[_reason(s) for s in signals[alert.id] if s.code != LEARNED],
            note_count=notes.get(alert.id, 0),
            assignee=Person(id=alert.assigned_to, email=emails[alert.assigned_to])
            if alert.assigned_to is not None
            else None,
            assigned_at=alert.assigned_at,
            closed_at=alert.closed_at,
            created_at=alert.created_at,
        )
        for alert in alerts
    ]


def describe(action: str, details: dict) -> str:
    """One line for the history timeline."""
    if action == "alert.status_changed":
        old, new = STATUS_NAMES[details["from"]], STATUS_NAMES[details["to"]]
        text = f"Status changed from {old} to {new}"
        if details.get("outcome"):
            text += f" ({OUTCOME_NAMES[details['outcome']]})"
        return text
    if action == "alert.assigned":
        if details.get("to") is None:
            return f"Unassigned from {details.get('from')}"
        return f"Assigned to {details['to']}"
    if action == "alert.outcome_changed":
        return f"Outcome changed to {OUTCOME_NAMES[details['to']]}"
    if action == "alert.note_added":
        return "Added a note"
    if action == "alert.attachment_added":
        return f"Attached {details.get('file_name', 'a file')}"
    return action


def detail(db: Session, alert: Alert, can_edit: bool) -> AlertOut:
    company_id = alert.company_id
    summary = summaries(db, company_id, [alert])[0]
    signals = _signals_by_alert(db, company_id, [alert.id])[alert.id]
    codes = related_codes(signals)
    found = records_by_ref(db, company_id, codes)
    notes = db.execute(
        select(AlertNote, User.email)
        .join(User, User.id == AlertNote.user_id)
        .where(AlertNote.company_id == company_id, AlertNote.alert_id == alert.id)
        .order_by(AlertNote.created_at, AlertNote.id)
    )
    # the file's bytes are deferred: listing never loads them
    attachments = db.execute(
        select(AlertAttachment, User.email)
        .join(User, User.id == AlertAttachment.uploaded_by)
        .where(AlertAttachment.company_id == company_id, AlertAttachment.alert_id == alert.id)
        .order_by(AlertAttachment.id)
    )
    return AlertOut(
        **summary.model_dump(),
        last_run_id=alert.last_run_id,
        signals=[SignalOut(**_reason(s).model_dump(), evidence=s.evidence or {}) for s in signals],
        related=[
            RelatedRecord(**found[code].model_dump(exclude={"detail"}))
            for code in codes
            if code in found
        ],
        notes=[
            NoteOut(id=n.id, note=n.note, author=email, created_at=n.created_at)
            for n, email in notes
        ],
        attachments=[
            AttachmentOut(
                id=a.id,
                file_name=a.file_name,
                content_type=a.content_type,
                size_bytes=a.size_bytes,
                uploaded_by=email,
                created_at=a.created_at,
            )
            for a, email in attachments
        ],
        history=[
            HistoryEvent(
                id=event.id,
                at=event.at,
                action=event.action,
                user=email,
                summary=describe(event.action, event.details),
                details=event.details,
            )
            for event, email in audit.events_for(db, company_id, audit.ALERT, alert.id)
        ],
        can_edit=can_edit,
    )


def assignees(db: Session, company_id: int) -> list[AssigneeOut]:
    """Members who can work on cases: admins and analysts of the company."""
    rows = db.execute(
        select(User.id, User.email, CompanyMember.role)
        .join(CompanyMember, CompanyMember.user_id == User.id)
        .where(
            CompanyMember.company_id == company_id,
            CompanyMember.role.in_(WRITER_ROLES),
            User.is_active,
        )
        .order_by(User.email)
    )
    return [AssigneeOut(id=i, email=email, role=role) for i, email, role in rows]


# ---------- review ----------


def update_alert(db: Session, alert: Alert, user: User, change: AlertUpdate) -> Alert:
    """Apply a status, assignee and outcome change. `alert` must be locked.

    Every check comes before any change, so a refused request leaves the alert untouched.
    Assigning an open alert, without naming a status, moves it into review.
    """
    sent = change.model_fields_set
    current = alert.status

    target = change.status if change.status else current
    if "assigned_to" in sent and change.assigned_to is not None and current == "open":
        target = change.status or "in_review"
    if target != current and target not in TRANSITIONS[current]:
        raise AlertConflict(
            f"A case that is {STATUS_NAMES[current].lower()} cannot go to "
            f"{STATUS_NAMES[target].lower()}"
        )

    outcome = alert.outcome
    if target == "resolved":
        outcome = change.outcome or alert.outcome
        if outcome is None:
            raise AlertError("Choose an outcome to resolve the case")
    elif change.outcome is not None:
        raise AlertError("An outcome can only be set when resolving a case")
    else:
        outcome = None
    if target == "false_alarm" and current != "false_alarm" and not change.note:
        raise AlertError("Write the reason this is a false alarm")

    new_assignee = alert.assigned_to
    if "assigned_to" in sent:
        new_assignee = change.assigned_to
        if new_assignee is not None and new_assignee not in {
            a.id for a in assignees(db, alert.company_id)
        }:
            raise AlertError("That person cannot review cases in this company")
        if new_assignee != alert.assigned_to and target in CLOSED_STATUSES:
            raise AlertConflict("A closed case cannot be reassigned; reopen it first")

    # ---- all checks passed ----
    emails = _emails(db, [alert.assigned_to, new_assignee])
    now = datetime.now(UTC)
    if new_assignee != alert.assigned_to:
        audit.record(
            db, alert.company_id, user, "alert.assigned", audit.ALERT, alert.id,
            **{"from": emails.get(alert.assigned_to), "to": emails.get(new_assignee)},
        )  # fmt: skip
        alert.assigned_to = new_assignee
        alert.assigned_at = now if new_assignee is not None else None

    if target != current:
        event = {"from": current, "to": target}
        if target == "resolved":
            event["outcome"] = outcome
        if change.note and target == "false_alarm":
            event["reason"] = change.note
        audit.record(db, alert.company_id, user, "alert.status_changed", audit.ALERT, alert.id,
                     **event)  # fmt: skip
        alert.status = target
        # the explanation describes the review status, and an outcome changes what it may say
        alert.explanation_id = None
        if target in CLOSED_STATUSES:
            alert.closed_at, alert.closed_by = now, user.id
        else:  # reopened, or back to open
            alert.closed_at = alert.closed_by = None
    elif target == "resolved" and outcome != alert.outcome:
        audit.record(db, alert.company_id, user, "alert.outcome_changed", audit.ALERT, alert.id,
                     **{"from": alert.outcome, "to": outcome})  # fmt: skip
        alert.explanation_id = None
    alert.outcome = outcome

    if change.note:
        add_note(db, alert, change.note, user)
    db.flush()
    return alert


def add_note(db: Session, alert: Alert, text: str, user: User) -> AlertNote:
    note = AlertNote(company_id=alert.company_id, alert_id=alert.id, user_id=user.id, note=text)
    db.add(note)
    db.flush()
    db.refresh(note)
    audit.record(db, alert.company_id, user, "alert.note_added", audit.ALERT, alert.id,
                 note_id=note.id)  # fmt: skip
    return note
