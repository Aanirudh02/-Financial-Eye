"""Validate rows for each entity and prepare them to be saved.

Validation reads the database but writes nothing. Each valid record becomes a `Unit` that
knows its source rows and how to save itself, so the caller can save all, some, or none.
Everything happens inside one company: parties and invoices are looked up in it, and every saved
row belongs to it.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.importers.cells import Row
from app.importers.columns import (
    BANK_TRANSACTION_COLUMNS,
    INVOICE_COLUMNS,
    PARTY_COLUMNS,
    PAYMENT_COLUMNS,
)
from app.importers.table import RowError, SourceRow
from app.models import BankTransaction, Invoice, InvoiceItem, Party, Payment
from app.schemas.party import PartyCreate
from app.services.invoice_math import MAX_MONEY, MAX_QUANTITY, LineInput, compute_amounts
from app.services.ledger import allocate, balance
from app.services.normalize import normalize_code, normalize_invoice_number, normalize_name
from app.services.parties import create_party

METHOD_ALIASES = {
    "neft": "bank", "rtgs": "bank", "imps": "bank", "transfer": "bank", "bank transfer": "bank",
    "check": "cheque", "chq": "cheque",
}  # fmt: skip
INVOICE_TYPE_ALIASES = {"sale": "sales", "purchases": "purchase"}
PARTY_FOR_INVOICE = {"sales": "customer", "purchase": "supplier"}
PARTY_FOR_DIRECTION = {"in": "customer", "out": "supplier"}
INVOICE_FOR_DIRECTION = {"in": "sales", "out": "purchase"}


@dataclass
class Unit:
    rows: list[int]
    save: Callable[[Session, int], None]  # (session, import batch id)


@dataclass
class Prepared:
    units: list[Unit] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)


def parties_by_code(db: Session, company_id: int) -> dict[str, Party]:
    return {
        party.code: party
        for party in db.scalars(select(Party).where(Party.company_id == company_id))
    }


def find_party(row: Row, parties: dict[str, Party], expected_type: str | None) -> Party | None:
    code = row.text("party_code", max_length=32)
    if code is None:
        return None
    party = parties.get(normalize_code(code))
    if party is None:
        row.error("party_code", f"no customer or supplier has code {code}; import parties first")
        return None
    if expected_type and party.party_type != expected_type:
        row.error("party_code", f"{party.code} is a {party.party_type}, not a {expected_type}")
        return None
    return party


# ---------- parties ----------


def prepare_parties(db: Session, company_id: int, rows: list[SourceRow]) -> Prepared:
    result = Prepared()
    existing = set(parties_by_code(db, company_id))
    first_row_of: dict[str, int] = {}
    for source in rows:
        row = Row(source)
        fields = {column: row.text(column, required=False) for column in PARTY_COLUMNS}
        try:
            party = PartyCreate.model_validate(
                {**fields, "party_type": (fields["party_type"] or "").lower() or None}
            )
        except ValidationError as error:
            for problem in error.errors():
                column = str(problem["loc"][0]) if problem["loc"] else None
                row.error(column, _party_message(column, problem))
            result.errors += row.errors
            continue
        if party.code in existing:
            row.error("code", f"{party.code} already exists")
        elif party.code in first_row_of:
            row.error("code", f"{party.code} is also on row {first_row_of[party.code]}")
        if row.errors:
            result.errors += row.errors
            continue
        first_row_of[party.code] = row.number
        result.units.append(Unit([row.number], _save_party(company_id, party)))
    return result


def _party_message(column: str | None, problem: dict) -> str:
    kind = problem["type"]
    if kind == "missing" or problem.get("input") is None:
        return "is required"
    if column == "party_type":
        return "must be customer or supplier"
    if column == "code" and kind == "string_pattern_mismatch":
        return "use up to 32 letters, digits, - or _, starting with a letter or digit"
    if column == "email" and kind == "string_pattern_mismatch":
        return "is not a valid email address"
    if kind == "string_too_long":
        return f"is longer than {problem['ctx']['max_length']} characters"
    return problem["msg"]


def _save_party(company_id: int, party: PartyCreate) -> Callable[[Session, int], None]:
    def save(db: Session, batch_id: int) -> None:
        create_party(db, company_id, **party.model_dump())

    return save


# ---------- invoices ----------


@dataclass
class _Line:
    row: Row
    description: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    discount_pct: Decimal | None


def prepare_invoices(db: Session, company_id: int, rows: list[SourceRow]) -> Prepared:
    """Consecutive rows with the same type, party, number and date form one invoice."""
    result = Prepared()
    parties = parties_by_code(db, company_id)
    groups: list[list[SourceRow]] = []
    previous_key = None
    for source in rows:
        key = tuple(
            str(source.values.get(c) or "").strip().lower()
            for c in ("invoice_type", "party_code", "invoice_number", "invoice_date")
        )
        if key != previous_key:
            groups.append([])
            previous_key = key
        groups[-1].append(source)

    for group in groups:
        unit = _prepare_invoice(company_id, group, parties)
        if isinstance(unit, Unit):
            result.units.append(unit)
        else:
            result.errors += unit
    return result


def _prepare_invoice(
    company_id: int, group: list[SourceRow], parties: dict[str, Party]
) -> Unit | list[RowError]:
    first = Row(group[0])
    invoice_type = first.choice("invoice_type", ("sales", "purchase"), INVOICE_TYPE_ALIASES)
    party = find_party(first, parties, PARTY_FOR_INVOICE.get(invoice_type or ""))
    number = first.text("invoice_number", max_length=64)
    invoice_date = first.date("invoice_date")
    due_date = first.date("due_date")
    tax_pct = first.decimal("tax_pct", 2, minimum=Decimal(0), maximum=Decimal(100))
    if invoice_date and due_date and due_date < invoice_date:
        first.error("due_date", "is before the invoice date")

    lines: list[_Line] = []
    for source in group:
        row = first if source is group[0] else Row(source)
        if row is not first:
            if row.date("due_date") != due_date:
                row.error("due_date", f"differs from row {first.number} of the same invoice")
            if row.decimal("tax_pct", 2) != tax_pct:
                row.error("tax_pct", f"differs from row {first.number} of the same invoice")
        lines.append(
            _Line(
                row,
                row.text("item_description"),
                row.decimal("quantity", 3, positive=True, maximum=MAX_QUANTITY),
                row.decimal("unit_price", 2, minimum=Decimal(0), maximum=MAX_MONEY),
                row.decimal(
                    "discount_pct", 2, default=Decimal(0), minimum=Decimal(0), maximum=Decimal(100)
                ),
            )
        )

    row_numbers = [source.number for source in group]
    errors = [error for line in lines for error in line.row.errors]
    if not errors:
        amounts = compute_amounts(
            [LineInput(ln.quantity, ln.unit_price, ln.discount_pct) for ln in lines], tax_pct
        )
        if amounts.subtotal > MAX_MONEY or amounts.total > MAX_MONEY:
            first.error(None, "the invoice total is too large")
            errors = first.errors
    if errors:
        if len(group) > 1:  # say why the other lines of this invoice were not imported either
            span = f"rows {row_numbers[0]}-{row_numbers[-1]}"
            errors.append(RowError(row_numbers[0], None, f"invoice on {span} not imported"))
        return errors

    def save(db: Session, batch_id: int) -> None:
        invoice = Invoice(
            company_id=company_id,
            invoice_type=invoice_type,
            party_id=party.id,
            invoice_number=number,
            invoice_number_normalized=normalize_invoice_number(number),
            invoice_date=invoice_date,
            due_date=due_date,
            tax_pct=tax_pct,
            subtotal=amounts.subtotal,
            discount_amount=amounts.discount_amount,
            tax_amount=amounts.tax_amount,
            total=amounts.total,
            import_batch_id=batch_id,
            items=[
                InvoiceItem(
                    company_id=company_id,
                    description=ln.description,
                    item_key=normalize_name(ln.description),
                    quantity=ln.quantity,
                    unit_price=ln.unit_price,
                    discount_pct=ln.discount_pct,
                    line_total=line_total,
                )
                for ln, line_total in zip(lines, amounts.line_totals, strict=True)
            ],
        )
        db.add(invoice)

    return Unit(row_numbers, save)


# ---------- payments ----------


class _OpenInvoices:
    """Invoices a payment can settle, looked up by party, type and normalised number."""

    def __init__(self, db: Session, company_id: int):
        self.by_key: dict[tuple, list[Invoice]] = defaultdict(list)
        statement = (
            select(Invoice)
            .where(Invoice.company_id == company_id, Invoice.status != "cancelled")
            .order_by(Invoice.invoice_date, Invoice.id)
        )
        for invoice in db.scalars(statement):
            key = (invoice.party_id, invoice.invoice_type, invoice.invoice_number_normalized)
            self.by_key[key].append(invoice)

    def find(self, party: Party, invoice_type: str, number: str) -> list[Invoice]:
        return self.by_key.get((party.id, invoice_type, normalize_invoice_number(number)), [])


def prepare_payments(db: Session, company_id: int, rows: list[SourceRow]) -> Prepared:
    result = Prepared()
    parties = parties_by_code(db, company_id)
    invoices = _OpenInvoices(db, company_id)
    for source in rows:
        row = Row(source)
        direction = row.choice("direction", ("in", "out"))
        party = find_party(row, parties, PARTY_FOR_DIRECTION.get(direction or ""))
        payment_date = row.date("payment_date")
        amount = row.decimal("amount", 2, positive=True, maximum=MAX_MONEY)
        method = row.choice("method", ("bank", "upi", "cash", "cheque", "card"), METHOD_ALIASES)
        reference = row.text("external_reference", required=False, max_length=64)
        number = row.text("invoice_number", required=False, max_length=64)
        candidates: list[Invoice] = []
        if number and party and direction:
            candidates = invoices.find(party, INVOICE_FOR_DIRECTION[direction], number)
            if not candidates:
                kind = INVOICE_FOR_DIRECTION[direction]
                row.error("invoice_number", f"{party.code} has no {kind} invoice numbered {number}")
        if row.errors:
            result.errors += row.errors
            continue
        result.units.append(
            Unit(
                [row.number],
                _save_payment(
                    direction, party, payment_date, amount, method, reference, candidates
                ),
            )
        )
    return result


def _save_payment(
    direction: str,
    party: Party,
    payment_date: date,
    amount: Decimal,
    method: str,
    reference: str | None,
    candidates: list[Invoice],
) -> Callable[[Session, int], None]:
    def save(db: Session, batch_id: int) -> None:
        payment = Payment(
            company_id=party.company_id,
            direction=direction,
            party_id=party.id,
            payment_date=payment_date,
            amount=amount,
            method=method,
            external_reference=reference,
            import_batch_id=batch_id,
        )
        # the oldest matching invoice with something left to pay; a payment with nothing left
        # to settle (e.g. a duplicate) is still stored, unallocated, so detection can see it
        invoice = next((inv for inv in candidates if balance(inv) > 0), None)
        if invoice is not None:
            allocate(payment, invoice, min(amount, balance(invoice)))
        db.add(payment)

    return save


# ---------- bank transactions ----------


def prepare_bank_transactions(db: Session, company_id: int, rows: list[SourceRow]) -> Prepared:
    result = Prepared()
    for source in rows:
        row = Row(source)
        values = {
            "txn_date": row.date("txn_date"),
            "description": row.text("description", required=False),
            "external_reference": row.text("external_reference", required=False, max_length=64),
            "amount": row.decimal("amount", 2, positive=True, maximum=MAX_MONEY),
            "direction": row.choice("direction", ("in", "out")),
        }
        if row.errors:
            result.errors += row.errors
            continue
        result.units.append(Unit([row.number], _save_bank_transaction(company_id, values)))
    return result


def _save_bank_transaction(company_id: int, values: dict) -> Callable[[Session, int], None]:
    def save(db: Session, batch_id: int) -> None:
        db.add(BankTransaction(**values, company_id=company_id, import_batch_id=batch_id))

    return save


ENTITIES = {
    "parties": (PARTY_COLUMNS, prepare_parties),
    "invoices": (INVOICE_COLUMNS, prepare_invoices),
    "payments": (PAYMENT_COLUMNS, prepare_payments),
    "bank-transactions": (BANK_TRANSACTION_COLUMNS, prepare_bank_transactions),
}
