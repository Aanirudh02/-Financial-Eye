from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.company import MyCompany


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class UserOut(BaseModel):
    id: int
    email: str
    is_superuser: bool
    companies: list[MyCompany]  # by name; the role differs per company
