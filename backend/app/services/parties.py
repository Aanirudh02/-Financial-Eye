from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Invoice, Party, Payment, User
from app.services import audit
from app.services.normalize import (
    normalize_code,
    normalize_email,
    normalize_name,
    normalize_phone,
    normalize_tax_id,
)


class DuplicateCodeError(Exception):
    def __init__(self, code: str):
        super().__init__(f"A party with code {code} already exists")


class PartyInUseError(Exception):
    def __init__(self, code: str):
        super().__init__(
            f"{code} has invoices or payments, so it cannot be deleted. "
            "Only a party without any records can be."
        )


def find_by_code(db: Session, company_id: int, code: str) -> Party | None:
    return db.scalar(
        select(Party).where(Party.company_id == company_id, Party.code == normalize_code(code))
    )


def get_party(db: Session, company_id: int, party_id: int) -> Party | None:
    return db.scalar(select(Party).where(Party.company_id == company_id, Party.id == party_id))


def create_party(
    db: Session,
    company_id: int,
    *,
    party_type: str,
    code: str,
    name: str,
    tax_id: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    is_related_party: bool = False,
    related_note: str | None = None,
) -> Party:
    code = normalize_code(code)
    if find_by_code(db, company_id, code):
        raise DuplicateCodeError(code)
    party = Party(
        company_id=company_id,
        party_type=party_type,
        code=code,
        name=name,
        name_normalized=normalize_name(name),
        tax_id=tax_id,
        email=email,
        phone=phone,
        tax_id_key=normalize_tax_id(tax_id),
        email_key=normalize_email(email),
        phone_key=normalize_phone(phone),
        is_related_party=is_related_party,
        related_note=related_note,
    )
    try:
        with db.begin_nested():  # a concurrent insert of the same code fails here, not later
            db.add(party)
    except IntegrityError as error:
        raise DuplicateCodeError(code) from error
    return party


def update_party(party: Party, changes: dict) -> Party:
    for field, value in changes.items():
        setattr(party, field, value)
    if "name" in changes:
        party.name_normalized = normalize_name(party.name)
    party.tax_id_key = normalize_tax_id(party.tax_id)
    party.email_key = normalize_email(party.email)
    party.phone_key = normalize_phone(party.phone)
    if not party.is_related_party:
        party.related_note = None  # the note explains the declaration
    return party


def delete_party(db: Session, party: Party, user: User | None = None) -> None:
    """Deletes a party that has no invoices (cancelled ones count too) and no payments."""
    for model in (Invoice, Payment):
        if db.scalar(
            select(model.id)
            .where(model.company_id == party.company_id, model.party_id == party.id)
            .limit(1)
        ):
            raise PartyInUseError(party.code)
    company_id, party_id, code = party.company_id, party.id, party.code
    details = {"code": code, "name": party.name, "party_type": party.party_type}
    try:
        with db.begin_nested():  # a record added at the same moment fails here, on its key
            db.delete(party)
    except IntegrityError as error:
        raise PartyInUseError(code) from error
    audit.record(db, company_id, user, "party.deleted", audit.PARTY, party_id, **details)
