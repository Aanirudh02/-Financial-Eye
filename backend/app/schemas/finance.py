"""Invoices, payments and bank transactions. Money goes out as a string ("12500.00")."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.schemas.party import PartyType
from app.services.invoice_math import MAX_MONEY, MAX_QUANTITY

InvoiceType = Literal["sales", "purchase"]
InvoiceStatus = Literal["unpaid", "partial", "paid", "cancelled"]
Direction = Literal["in", "out"]
Method = Literal["bank", "upi", "cash", "cheque", "card"]

Money = Annotated[Decimal, Field(ge=0, le=MAX_MONEY, decimal_places=2)]
PositiveMoney = Annotated[Decimal, Field(gt=0, le=MAX_MONEY, decimal_places=2)]
Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Number = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


def _blank_to_none(value: object) -> object:
    if isinstance(value, str):
        return value.strip() or None
    return value


Reference = Annotated[
    Annotated[str, StringConstraints(max_length=64)] | None, BeforeValidator(_blank_to_none)
]

# ---------- input ----------


class InvoiceLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: Text
    quantity: Annotated[Decimal, Field(gt=0, le=MAX_QUANTITY, decimal_places=3)]
    unit_price: Money
    discount_pct: Percent = Decimal(0)


class InvoiceFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    party_id: int
    invoice_number: Number
    invoice_date: date
    due_date: date
    tax_pct: Percent = Decimal(0)
    items: Annotated[list[InvoiceLineIn], Field(min_length=1, max_length=200)]

    @model_validator(mode="after")
    def due_after_invoice(self) -> "InvoiceFields":
        if self.due_date < self.invoice_date:
            raise ValueError("due_date is before invoice_date")
        return self


class InvoiceCreate(InvoiceFields):
    invoice_type: InvoiceType


class InvoiceUpdate(InvoiceFields):
    """Replaces the invoice. The type cannot change: the reference code depends on it."""


class AllocationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_id: int
    amount: PositiveMoney


class PaymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    direction: Direction
    party_id: int
    payment_date: date
    amount: PositiveMoney
    method: Method
    external_reference: Reference = None
    allocations: Annotated[list[AllocationIn], Field(max_length=50)] = []

    @model_validator(mode="after")
    def allocations_fit(self) -> "PaymentCreate":
        ids = [a.invoice_id for a in self.allocations]
        if len(ids) != len(set(ids)):
            raise ValueError("an invoice appears more than once in allocations")
        if sum((a.amount for a in self.allocations), Decimal(0)) > self.amount:
            raise ValueError("allocations add up to more than the payment amount")
        return self


# ---------- output ----------


class PartyRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    party_type: PartyType


class RecordRef(BaseModel):
    id: int
    ref_code: str


class DuplicateWarning(BaseModel):
    """An existing record that looks like the one just saved. Saving is not blocked."""

    id: int
    ref_code: str
    reason: str


class InvoiceSummary(BaseModel):
    id: int
    ref_code: str
    invoice_type: InvoiceType
    party: PartyRef
    invoice_number: str
    invoice_date: date
    due_date: date
    total: Decimal
    amount_paid: Decimal
    balance: Decimal
    status: InvoiceStatus
    is_overdue: bool
    days_overdue: int
    created_at: datetime


class InvoiceItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    description: str
    quantity: Decimal
    unit_price: Decimal
    discount_pct: Decimal
    line_total: Decimal


class InvoiceAllocationOut(BaseModel):
    payment: RecordRef
    payment_date: date
    method: Method
    amount: Decimal


class InvoiceOut(InvoiceSummary):
    tax_pct: Decimal
    subtotal: Decimal
    discount_amount: Decimal
    tax_amount: Decimal
    items: list[InvoiceItemOut]
    allocations: list[InvoiceAllocationOut]
    import_batch_id: int | None


class InvoiceSaved(BaseModel):
    invoice: InvoiceOut
    warnings: list[DuplicateWarning]


class PaymentSummary(BaseModel):
    id: int
    ref_code: str
    direction: Direction
    party: PartyRef
    payment_date: date
    amount: Decimal
    method: Method
    external_reference: str | None
    allocated: Decimal
    unallocated: Decimal
    created_at: datetime


class PaymentAllocationOut(BaseModel):
    invoice: RecordRef
    invoice_number: str
    amount: Decimal


class PaymentOut(PaymentSummary):
    allocations: list[PaymentAllocationOut]
    bank_transaction: RecordRef | None
    import_batch_id: int | None


class PaymentSaved(BaseModel):
    payment: PaymentOut
    warnings: list[DuplicateWarning]


class BankTransactionOut(BaseModel):
    id: int
    ref_code: str
    txn_date: date
    description: str | None
    external_reference: str | None
    amount: Decimal
    direction: Direction
    matched_payment: RecordRef | None


class AutoMatchResult(BaseModel):
    matched: int
    still_unmatched: int
