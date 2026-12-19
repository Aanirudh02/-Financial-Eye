"""Evidence packs: the only thing the AI ever sees.

A service builds each pack from the current company's records (the session is scoped to that
company, and every query here filters by it as well). The pack holds no database ids, no email
addresses and nothing from another company. Text that came from imported files or from reviewers
(party names, item names, invoice numbers, notes) sits under known keys, so the validator can
treat it as data, and the prompt tells the model it is not instructions.

`refs` maps each reference code in the pack to its record, so the page can link citations; it is
kept beside the pack and never sent.
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ml.scoring import LEARNED
from app.models import Alert
from app.schemas.alerts import AlertOut, AlertRecord, RelatedRecord
from app.services import alerts as alert_service
from app.services import dashboard
from app.services.parties import get_party

# keys whose string values are data written by people or imported files, never instructions
DATA_TEXT_KEYS = frozenset({
    "name", "number", "invoice_number", "related_invoice_number", "external_reference", "item",
    "note", "file_name", "question", "description", "event", "reference",
})  # fmt: skip


@dataclass(frozen=True)
class RefTarget:
    entity_type: str  # invoice or payment
    id: int
    label: str  # "sales invoice", "payment received", ...


@dataclass
class Pack:
    kind: str  # explanation, report or answer
    data: dict
    refs: dict[str, RefTarget] = field(default_factory=dict)
    # the strongest signal's code: the summary must speak to it
    strongest: str | None = None
    # the case was resolved with the outcome "suspected fraud": the text may say "suspected fraud"
    allow_suspected_fraud: bool = False

    def to_json(self) -> str:
        return json.dumps(self.data, ensure_ascii=False, default=_plain, sort_keys=True)

    def input_hash(self) -> str:
        return hashlib.sha256(self.to_json().encode()).hexdigest()


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"not JSON: {type(value).__name__}")


def plain(value: Any) -> Any:
    """The value as the model sees it: JSON types only (amounts as strings, dates as ISO)."""
    return json.loads(json.dumps(value, default=_plain))


def _party(party) -> dict:
    return {"code": party.code, "name": party.name, "type": party.party_type}


def _record(record: AlertRecord | RelatedRecord) -> dict:
    out = {
        "ref_code": record.ref_code,
        "kind": record.kind,
        "party": _party(record.party),
        "date": record.date,
        "amount": record.amount,
        "number": record.number,
    }
    if isinstance(record, AlertRecord):
        out["status_or_method"] = record.detail
    return out


def _party_profile(db: Session, company_id: int, party_id: int, alert_id: int, today: date):
    party = get_party(db, company_id, party_id)
    if party is None:
        return None
    figures = dashboard.party_summary(db, party, today)
    statement = alert_service.filtered(
        company_id, alert_service.AlertFilters(party_id=party_id, include_inactive=True)
    ).where(Alert.id != alert_id)
    others = statement.subquery()
    statuses = db.execute(select(others.c.status, func.count()).group_by(others.c.status))
    past = {status: count for status, count in statuses}
    return {
        "as_of": figures.as_of,
        "invoiced_total": figures.invoiced_total,
        "invoice_count": figures.invoice_count,
        "outstanding": figures.outstanding,
        "overdue": figures.overdue,
        "payments_total": figures.payments_total,
        "payment_count": figures.payment_count,
        "unallocated_payments": figures.unallocated,
        "last_invoice_date": figures.last_invoice_date,
        "last_payment_date": figures.last_payment_date,
        "other_flagged_records": {
            "open_or_in_review": past.get("open", 0) + past.get("in_review", 0),
            "resolved": past.get("resolved", 0),
            "false_alarm": past.get("false_alarm", 0),
        },
    }


def _refs(detail: AlertOut) -> dict[str, RefTarget]:
    refs: dict[str, RefTarget] = {}
    if detail.record is not None:
        r = detail.record
        refs[r.ref_code] = RefTarget(r.entity_type, r.id, r.kind)
    for r in detail.related:
        refs[r.ref_code] = RefTarget(r.entity_type, r.id, r.kind)
    return refs


def explanation_pack(db: Session, alert: Alert, today: date) -> Pack:
    """The record, its signals and evidence, related records and a short party profile. The learned
    model's entry is left out: it ranks the record, and the reasons are in the signals."""
    detail = alert_service.detail(db, alert, can_edit=False)
    return _alert_pack("explanation", db, alert, detail, today)


def _alert_pack(kind: str, db: Session, alert: Alert, detail: AlertOut, today: date) -> Pack:
    record = detail.record
    data: dict[str, Any] = {
        "today": today,
        "flag": {
            "risk_score": detail.risk_score,
            "risk_level": detail.risk_level,
            "review_status": detail.status,
            "outcome": detail.outcome,
        },
        "record": _record(record) if record is not None else None,
        "signals": [  # strongest first
            {"code": s.code, "source": s.source, "points": s.points, "message": s.message,
             "evidence": s.evidence}  # fmt: skip
            for s in detail.signals if s.code != LEARNED
        ],
        "related_records": [_record(r) for r in detail.related],
        "party_profile": _party_profile(db, alert.company_id, record.party.id, alert.id, today)
        if record is not None
        else None,
    }
    return Pack(
        kind=kind,
        data=plain(data),
        refs=_refs(detail),
        strongest=detail.signals[0].code if detail.signals else None,
        allow_suspected_fraud=detail.status == "resolved" and detail.outcome == "suspected_fraud",
    )


def report_pack(db: Session, alert: Alert, today: date) -> tuple[Pack, AlertOut]:
    """The explanation pack plus notes, the outcome and the history. People are named only as
    "Reviewer 1", "Reviewer 2"...: their email addresses are not sent to the AI."""
    detail = alert_service.detail(db, alert, can_edit=False)
    pack = _alert_pack("report", db, alert, detail, today)
    people: dict[str, str] = {}

    def who(email: str | None) -> str:
        if email is None:
            return "the system"
        return people.setdefault(email, f"Reviewer {len(people) + 1}")

    def hide_emails(text: str) -> str:
        for email in sorted(people, key=len, reverse=True):
            text = text.replace(email, people[email])
        return text

    for event in detail.history:
        who(event.user)
        for key in ("from", "to"):
            value = event.details.get(key)
            if isinstance(value, str) and "@" in value:
                who(value)
    notes = [{"by": who(n.author), "date": n.created_at, "note": n.note} for n in detail.notes]
    history = [
        {"date": e.at, "by": who(e.user), "event": hide_emails(e.summary)} for e in detail.history
    ]
    pack.data |= plain({
        "case": {
            "assignee": who(detail.assignee.email) if detail.assignee else None,
            "closed_on": detail.closed_at,
        },
        "notes": notes,
        "history": history,
        "attachments": [{"file_name": a.file_name} for a in detail.attachments],
    })  # fmt: skip
    return pack, detail
