"""Create, replace and cancel invoices typed in through the form.

Amounts are always computed from the lines (`compute_amounts`), never taken from the client.
"""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Invoice, InvoiceItem, Party, User
from app.schemas.finance import DuplicateWarning, InvoiceCreate, InvoiceFields, InvoiceUpdate
from app.services import audit
from app.services.invoice_math import MAX_MONEY, InvoiceAmounts, LineInput, compute_amounts
from app.services.ledger import settled_status
from app.services.normalize import normalize_invoice_number, normalize_name
from app.services.parties import get_party

PARTY_FOR_INVOICE = {"sales": "customer", "purchase": "supplier"}
NEAR_DUPLICATE_DAYS = 7
MAX_WARNINGS = 5


class InvoiceError(Exception):
    """The request cannot be applied; the message says why (HTTP 422)."""


class InvoiceConflict(Exception):
    """The invoice's current state forbids the change (HTTP 409)."""


def _check_party(db: Session, company_id: int, party_id: int, invoice_type: str) -> Party:
    party = get_party(db, company_id, party_id)
    if party is None:
        raise InvoiceError(f"party {party_id} does not exist")
    expected = PARTY_FOR_INVOICE[invoice_type]
    if party.party_type != expected:
        raise InvoiceError(
            f"{party.code} is a {party.party_type}; a {invoice_type} invoice needs a {expected}"
        )
    return party


def _amounts(data: InvoiceFields) -> InvoiceAmounts:
    amounts = compute_amounts(
        [LineInput(line.quantity, line.unit_price, line.discount_pct) for line in data.items],
        data.tax_pct,
    )
    if amounts.subtotal > MAX_MONEY or amounts.total > MAX_MONEY:
        raise InvoiceError("the invoice total is too large")
    return amounts


def _apply(invoice: Invoice, data: InvoiceFields, amounts: InvoiceAmounts) -> None:
    invoice.party_id = data.party_id
    invoice.invoice_number = data.invoice_number
    invoice.invoice_number_normalized = normalize_invoice_number(data.invoice_number)
    invoice.invoice_date = data.invoice_date
    invoice.due_date = data.due_date
    invoice.tax_pct = data.tax_pct
    invoice.subtotal = amounts.subtotal
    invoice.discount_amount = amounts.discount_amount
    invoice.tax_amount = amounts.tax_amount
    invoice.total = amounts.total
    invoice.items = [
        InvoiceItem(
            company_id=invoice.company_id,
            description=line.description,
            item_key=normalize_name(line.description),
            quantity=line.quantity,
            unit_price=line.unit_price,
            discount_pct=line.discount_pct,
            line_total=line_total,
        )
        for line, line_total in zip(data.items, amounts.line_totals, strict=True)
    ]


def duplicate_warnings(db: Session, invoice: Invoice) -> list[DuplicateWarning]:
    """Invoices of the same party and type with the same number, or the same total within a week.

    Duplicates are allowed (they must exist to be investigated), so these only warn.
    """
    others = select(Invoice).where(
        Invoice.company_id == invoice.company_id,
        Invoice.id != invoice.id,
        Invoice.party_id == invoice.party_id,
        Invoice.invoice_type == invoice.invoice_type,
        Invoice.status != "cancelled",
    )
    warnings: list[DuplicateWarning] = []
    same_number = db.scalars(
        others.where(Invoice.invoice_number_normalized == invoice.invoice_number_normalized)
        .order_by(Invoice.invoice_date, Invoice.id)
        .limit(MAX_WARNINGS)
    )
    for other in same_number:
        warnings.append(
            DuplicateWarning(
                id=other.id,
                ref_code=other.ref_code,
                reason=f"same invoice number {other.invoice_number} ({other.invoice_date})",
            )
        )
    window = timedelta(days=NEAR_DUPLICATE_DAYS)
    same_total = db.scalars(
        others.where(
            Invoice.total == invoice.total,
            Invoice.invoice_number_normalized != invoice.invoice_number_normalized,
            Invoice.invoice_date.between(
                invoice.invoice_date - window, invoice.invoice_date + window
            ),
        )
        .order_by(Invoice.invoice_date, Invoice.id)
        .limit(MAX_WARNINGS)
    )
    for other in same_total:
        warnings.append(
            DuplicateWarning(
                id=other.id,
                ref_code=other.ref_code,
                reason=f"same total {other.total} within {NEAR_DUPLICATE_DAYS} days "
                f"(number {other.invoice_number}, {other.invoice_date})",
            )
        )
    return warnings[:MAX_WARNINGS]


def snapshot(invoice: Invoice) -> dict:
    """What an edit can change, for the audit trail."""
    return {
        "party_id": invoice.party_id,
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date,
        "due_date": invoice.due_date,
        "tax_pct": invoice.tax_pct,
        "subtotal": invoice.subtotal,
        "discount_amount": invoice.discount_amount,
        "tax_amount": invoice.tax_amount,
        "total": invoice.total,
        "items": [
            [item.description, item.quantity, item.unit_price, item.discount_pct]
            for item in invoice.items
        ],
    }


def create_invoice(
    db: Session, company_id: int, data: InvoiceCreate, user: User | None = None
) -> Invoice:
    _check_party(db, company_id, data.party_id, data.invoice_type)
    invoice = Invoice(
        company_id=company_id,
        invoice_type=data.invoice_type,
        amount_paid=0,
        status="unpaid",
        created_by=user.id if user else None,
    )
    _apply(invoice, data, _amounts(data))
    db.add(invoice)
    db.flush()
    db.refresh(invoice)  # ref_code is generated by the database
    audit.record(
        db, company_id, user, "invoice.created", audit.INVOICE, invoice.id,
        ref_code=invoice.ref_code, party_id=invoice.party_id, total=invoice.total,
    )  # fmt: skip
    return invoice


def get_invoice(db: Session, company_id: int, invoice_id: int, lock: bool = False):
    """The company's invoice, or None. `lock` takes a row lock, so a payment allocated at the
    same moment cannot race an edit or a cancel."""
    statement = select(Invoice).where(Invoice.company_id == company_id, Invoice.id == invoice_id)
    return db.scalar(statement.with_for_update() if lock else statement)


def replace_invoice(
    db: Session, invoice: Invoice, data: InvoiceUpdate, user: User | None = None
) -> Invoice:
    """`invoice` must be locked (`get_invoice(..., lock=True)`)."""
    # every check comes before any change, so a refused edit leaves the session untouched
    if invoice.status == "cancelled":
        raise InvoiceConflict("a cancelled invoice cannot be edited")
    if data.party_id != invoice.party_id:
        if invoice.amount_paid > 0:
            raise InvoiceConflict("the party cannot change once payments are allocated")
        _check_party(db, invoice.company_id, data.party_id, invoice.invoice_type)
    amounts = _amounts(data)
    if amounts.total < invoice.amount_paid:
        raise InvoiceConflict(
            f"the new total {amounts.total} is less than the {invoice.amount_paid} "
            "already paid against it"
        )
    before = snapshot(invoice)
    _apply(invoice, data, amounts)
    invoice.status = settled_status(invoice)
    db.flush()
    changed = audit.changes(before, snapshot(invoice))
    if changed:
        audit.record(
            db, invoice.company_id, user, "invoice.updated", audit.INVOICE, invoice.id,
            ref_code=invoice.ref_code, changes=changed,
        )  # fmt: skip
    return invoice


def cancel_invoice(db: Session, invoice: Invoice, user: User | None = None) -> Invoice:
    """`invoice` must be locked. Financial rows are never deleted, only cancelled."""
    if invoice.status == "cancelled":
        raise InvoiceConflict("the invoice is already cancelled")
    if invoice.amount_paid > 0:
        raise InvoiceConflict(
            f"{invoice.amount_paid} is already paid against this invoice; "
            "an invoice with payments cannot be cancelled"
        )
    invoice.status = "cancelled"
    db.flush()
    audit.record(
        db, invoice.company_id, user, "invoice.cancelled", audit.INVOICE, invoice.id,
        ref_code=invoice.ref_code, total=invoice.total,
    )  # fmt: skip
    return invoice
