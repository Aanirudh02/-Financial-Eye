"""Database rules that the importer and detection rely on."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import COMPANY_SCOPE
from app.models import ImportBatch, Invoice, Party, Payment, User

# every test here writes rows of the test company
pytestmark = pytest.mark.usefixtures("company")


def current_company(db: Session) -> int:
    return db.info[COMPANY_SCOPE][0]


def make_party(db: Session, party_type: str = "customer", code: str = "C001") -> Party:
    party = Party(company_id=current_company(db), party_type=party_type, code=code,
                  name="Acme Ltd", name_normalized="acme")  # fmt: skip
    db.add(party)
    db.flush()
    return party


def make_invoice(db: Session, party: Party, **overrides) -> Invoice:
    values = dict(
        company_id=party.company_id,
        invoice_type="sales",
        party_id=party.id,
        invoice_number="INV-1",
        invoice_number_normalized="inv1",
        invoice_date=date(2026, 1, 1),
        due_date=date(2026, 1, 31),
        subtotal=Decimal("100.00"),
        discount_amount=Decimal("10.00"),
        tax_amount=Decimal("18.00"),
        total=Decimal("108.00"),
    )
    invoice = Invoice(**(values | overrides))
    db.add(invoice)
    db.flush()
    db.refresh(invoice)
    return invoice


def test_reference_codes_come_from_the_database(db: Session):
    party = make_party(db)
    sales = make_invoice(db, party)
    purchase = make_invoice(db, party, invoice_type="purchase")
    payment = Payment(
        company_id=party.company_id,
        direction="in",
        party_id=party.id,
        payment_date=date(2026, 1, 5),
        amount=Decimal("108.00"),
        method="bank",
    )
    db.add(payment)
    db.flush()
    db.refresh(payment)

    assert sales.ref_code == f"SI-{sales.id:06d}"
    assert purchase.ref_code == f"PI-{purchase.id:06d}"
    assert payment.ref_code == f"PM-{payment.id:06d}"


def test_duplicate_invoice_numbers_can_be_stored(db: Session):
    party = make_party(db)
    first = make_invoice(db, party)
    second = make_invoice(db, party)
    assert first.invoice_number == second.invoice_number


def test_overpaid_invoice_can_be_stored(db: Session):
    """A duplicate payment pushes amount_paid past total; detection needs to see it."""
    invoice = make_invoice(db, make_party(db), amount_paid=Decimal("216.00"), status="paid")
    assert invoice.amount_paid > invoice.total


@pytest.mark.parametrize(
    "overrides",
    [
        {"total": Decimal("100.00")},  # does not add up
        {"due_date": date(2025, 12, 31)},  # due before invoice date
        {"amount_paid": Decimal("-1.00")},
        {"status": "lost"},
        {"invoice_type": "credit"},
    ],
)
def test_invalid_invoices_are_rejected(db: Session, overrides: dict):
    party = make_party(db)
    with pytest.raises(IntegrityError):
        make_invoice(db, party, **overrides)


def test_same_file_cannot_be_loaded_twice_but_can_be_retried(db: Session):
    user = User(email="analyst@example.com", password_hash="x")
    db.add(user)
    db.flush()

    def batch(rows_imported: int) -> ImportBatch:
        return ImportBatch(
            company_id=current_company(db),
            file_name="invoices.csv",
            file_sha256="a" * 64,
            entity_type="invoices",
            status="completed" if rows_imported else "failed",
            rows_total=10,
            rows_imported=rows_imported,
            rows_failed=10 - rows_imported,
            uploaded_by=user.id,
        )

    db.add_all([batch(0), batch(0), batch(10)])
    db.flush()

    db.add(batch(10))
    with pytest.raises(IntegrityError):
        db.flush()
