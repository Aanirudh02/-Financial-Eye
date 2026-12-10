from dataclasses import dataclass, field
from typing import Literal

EntityType = Literal["invoice", "payment"]


@dataclass(frozen=True)
class Signal:
    """One reason a record looks wrong. Several signals on one record combine into its score."""

    entity_type: EntityType
    entity_id: int
    code: str
    source: Literal["rule", "ml"]
    points: int
    message: str
    # values, baseline and related reference codes ("related": ["PI-000123"]); JSON only
    evidence: dict = field(default_factory=dict)


def money(value: float) -> str:
    return f"₹{value:,.2f}"
