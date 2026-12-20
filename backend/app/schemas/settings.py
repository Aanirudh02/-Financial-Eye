from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field

Limit = Annotated[Decimal | None, Field(gt=0, max_digits=14, decimal_places=2)]


class ApprovalLimits(BaseModel):
    """The amount above which a document needs approval, by kind. Empty means no limit.

    Detection flags records that sit just under a limit (NEAR_APPROVAL_LIMIT)."""

    sales: Limit = None
    purchase: Limit = None
    in_: Limit = Field(None, alias="in")
    out: Limit = None

    model_config = {"populate_by_name": True, "extra": "forbid"}
