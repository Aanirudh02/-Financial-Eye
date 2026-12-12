from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Party
from app.services.normalize import normalize_code, normalize_name


class DuplicateCodeError(Exception):
    def __init__(self, code: str):
        super().__init__(f"A party with code {code} already exists")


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
    return party
