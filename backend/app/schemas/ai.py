"""AI texts as the page receives them. The page renders them as plain text, never as HTML."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

AiKind = Literal["explanation", "answer", "report"]


class AiPoint(BaseModel):
    text: str
    cites: list[str]


class AiText(BaseModel):
    summary: str
    points: list[AiPoint]
    caveats: list[str]


class Citation(BaseModel):
    """A cited record, numbered in the order it is first cited, with a link target."""

    number: int
    ref_code: str
    entity_type: Literal["invoice", "payment"]
    id: int
    label: str


class AiResult(BaseModel):
    id: int | None  # the stored output; None for a template made without calling a model
    kind: AiKind
    text: AiText
    source: Literal["ai", "template"]
    model: str  # the model's name, or "template"
    # why a template is shown instead of AI text, when that is worth saying
    notice: str | None
    citations: list[Citation]
    created_at: datetime | None


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class AssistantStatus(BaseModel):
    available: bool  # false without an API key: questions are off, everything else works
    model: str | None
    used_today: int  # AI calls made for this company today
    daily_cap: int
