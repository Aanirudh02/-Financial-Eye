from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
)

from app.services.normalize import normalize_code

PartyType = Literal["customer", "supplier"]


def _blank_to_none(value: object) -> object:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Code = Annotated[
    str,
    BeforeValidator(lambda v: normalize_code(v) if isinstance(v, str) else v),
    StringConstraints(max_length=32, pattern=r"^[A-Z0-9][A-Z0-9_\-]{0,31}$"),
]
ShortText = Annotated[str, StringConstraints(max_length=32)]
EmailText = Annotated[
    str,
    StringConstraints(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
    AfterValidator(str.lower),
]
# blank input means "none"
OptionalText = Annotated[ShortText | None, BeforeValidator(_blank_to_none)]
RelatedNote = Annotated[
    Annotated[str, StringConstraints(max_length=500)] | None, BeforeValidator(_blank_to_none)
]
Email = Annotated[EmailText | None, BeforeValidator(_blank_to_none)]


class PartyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    party_type: PartyType
    code: Code = Field(description="Your code for the party, e.g. C001. Upper-cased; unique.")
    name: Name
    tax_id: OptionalText = None
    email: Email = None
    phone: OptionalText = None
    is_related_party: bool = False
    related_note: RelatedNote = None


class PartyUpdate(BaseModel):
    """Type and code cannot change: invoices and imports refer to them."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    tax_id: OptionalText = None
    email: Email = None
    phone: OptionalText = None
    is_related_party: bool | None = None
    related_note: RelatedNote = None


class PartyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    party_type: PartyType
    code: str
    name: str
    tax_id: str | None
    email: str | None
    phone: str | None
    is_related_party: bool
    related_note: str | None
    created_at: datetime
