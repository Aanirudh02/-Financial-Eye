"""Record payments typed in through the form and allocate them to invoices."""

from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Invoice, Payment, User
from app.schemas.finance import DuplicateWarning, PaymentCreate
from app.services import audit
from app.services.ledger import allocate, balance
from app.services.normalize import normalize_reference
from app.services.parties import get_party

PARTY_FOR_DIRECTION = {"in": "customer", "out": "supplier"}
INVOICE_FOR_DIRECTION = {"in": "sales", "out": "purchase"}
NEAR_DUPLICATE_DAYS = 3
MAX_WARNINGS = 5


class PaymentError(Exception):
    """The request cannot be applied; the message says why (HTTP 422)."""


def create_payment(
    db: Session, company_id: int, data: PaymentCreate, user: User | None = None
) -> Payment:
    party = get_party(db, company_id, data.party_id)
    if party is None:
        raise PaymentError(f"party {data.party_id} does not exist")
    expected = PARTY_FOR_DIRECTION[data.direction]
    if party.party_type != expected:
        raise PaymentError(
            f"{party.code} is a {party.party_type}; a payment {data.direction} needs a {expected}"
        )

    # lock in id order, so two payments for the same invoices cannot deadlock or overpay
    wanted = sorted(data.allocations, key=lambda a: a.invoice_id)
    invoices = {
        invoice.id: invoice
        for invoice in db.scalars(
            select(Invoice)
            .where(
                Invoice.company_id == company_id,
                Invoice.id.in_([a.invoice_id for a in wanted]),
            )
            .order_by(Invoice.id)
            .with_for_update()
        )
    }
    invoice_type = INVOICE_FOR_DIRECTION[data.direction]
    for allocation in wanted:
        invoice = invoices.get(allocation.invoice_id)
        if invoice is None:
            raise PaymentError(f"invoice {allocation.invoice_id} does not exist")
        if invoice.party_id != party.id:
            raise PaymentError(f"{invoice.ref_code} belongs to another party")
        if invoice.invoice_type != invoice_type:
            raise PaymentError(f"{invoice.ref_code} is not a {invoice_type} invoice")
        if invoice.status == "cancelled":
            raise PaymentError(f"{invoice.ref_code} is cancelled")
        if allocation.amount > balance(invoice):
            raise PaymentError(
                f"{allocation.amount} is more than the {balance(invoice)} still due on "
                f"{invoice.ref_code}"
            )

    payment = Payment(
        company_id=company_id,
        direction=data.direction,
        party_id=party.id,
        payment_date=data.payment_date,
        amount=data.amount,
        method=data.method,
        external_reference=data.external_reference,
        created_by=user.id if user else None,
    )
    for allocation in data.allocations:
        allocate(payment, invoices[allocation.invoice_id], allocation.amount)
    db.add(payment)
    db.flush()
    db.refresh(payment)  # ref_code and allocated_amount come from the database
    audit.record(
        db, company_id, user, "payment.created", audit.PAYMENT, payment.id,
        ref_code=payment.ref_code, direction=payment.direction, party_id=payment.party_id,
        amount=payment.amount,
        allocations=[[invoices[a.invoice_id].ref_code, a.amount] for a in data.allocations],
    )  # fmt: skip
    return payment


def duplicate_warnings(db: Session, payment: Payment) -> list[DuplicateWarning]:
    """Payments with the same reference and amount, or the same party, direction and amount
    within a few days. Duplicates are allowed (they must exist to be investigated)."""
    reference = normalize_reference(payment.external_reference)
    window = timedelta(days=NEAR_DUPLICATE_DAYS)
    near = (
        (Payment.party_id == payment.party_id)
        & (Payment.direction == payment.direction)
        & Payment.payment_date.between(payment.payment_date - window, payment.payment_date + window)
    )
    conditions = [near]
    if reference:
        conditions.append(
            func.regexp_replace(func.upper(Payment.external_reference), "[^A-Z0-9]", "", "g")
            == reference
        )
    others = db.scalars(
        select(Payment)
        .where(
            Payment.company_id == payment.company_id,
            Payment.id != payment.id,
            Payment.amount == payment.amount,
            or_(*conditions),
        )
        .order_by(Payment.payment_date, Payment.id)
        .limit(MAX_WARNINGS)
    )
    warnings = []
    for other in others:
        if reference and normalize_reference(other.external_reference) == reference:
            reason = f"same reference {other.external_reference} and amount {other.amount}"
        else:
            reason = f"same party and amount {other.amount} on {other.payment_date}"
        warnings.append(DuplicateWarning(id=other.id, ref_code=other.ref_code, reason=reason))
    return warnings
