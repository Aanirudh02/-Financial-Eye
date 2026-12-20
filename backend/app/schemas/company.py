from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.dashboard import Summary
from app.schemas.party import Code, Name

CompanyRole = Literal["admin", "analyst", "viewer"]


class CompanyRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str


class MyCompany(CompanyRef):
    """A company the signed-in user belongs to, with their role there."""

    role: CompanyRole


class CompanyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Code
    name: Name


class CompanyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    is_active: bool | None = None


class CompanyOut(CompanyRef):
    is_active: bool
    member_count: int
    created_at: datetime


class MemberOut(BaseModel):
    user_id: int
    email: str
    role: CompanyRole
    created_at: datetime


class MemberAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Annotated[str, Field(min_length=3, max_length=254)]
    role: CompanyRole


class MemberUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: CompanyRole


class CompanySummary(BaseModel):
    company: CompanyRef
    summary: Summary


class ConsolidatedSummary(BaseModel):
    """The sum over every company the user belongs to, and each company's own figures."""

    total: Summary
    companies: list[CompanySummary]
