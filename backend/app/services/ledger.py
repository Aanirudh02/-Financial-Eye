"""Invoice balances and statuses. The importer, the payment form and the invoice form all change
`amount_paid` through here, so the status always agrees with the amounts.
"""

from datetime import date
from decimal import Decimal

from app.models import Invoice, Payment, PaymentAllocation

OPEN_STATUSES = ("unpaid", "partial")


def balance(invoice: Invoice) -> Decimal:
    return invoice.total - invoice.amount_paid


def settled_status(invoice: Invoice) -> str:
    if invoice.status == "cancelled":
        return "cancelled"
    if invoice.amount_paid >= invoice.total:
        return "paid"
    return "partial" if invoice.amount_paid > 0 else "unpaid"


def is_overdue(invoice: Invoice, today: date) -> bool:
    return invoice.status in OPEN_STATUSES and invoice.due_date < today


def allocate(payment: Payment, invoice: Invoice, amount: Decimal) -> None:
    """Apply `amount` of the payment to the invoice. The caller checks it fits the balance."""
    if payment.company_id != invoice.company_id:
        raise ValueError("a payment can only settle invoices of its own company")
    payment.allocations.append(
        PaymentAllocation(company_id=payment.company_id, invoice=invoice, amount=amount)
    )
    invoice.amount_paid += amount
    invoice.status = settled_status(invoice)
