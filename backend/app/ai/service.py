"""Writing AI texts: ask the model, validate, retry once, fall back to a template, store the result.

Without a client (no key) the template is returned at once and nothing is stored, so the app
works the same without AI. When a model is called, the output is stored in `ai_outputs` with
every attempt's check results, whether or not the model's text was finally used.

Limits: each user may start `ai_requests_per_minute` model calls a minute (HTTP 429 above that),
and each company `ai_daily_cap_per_company` a day; above the daily cap, explanations and reports
use templates and questions are refused.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import prompts, templates
from app.ai.client import LLMClient, LLMUnavailable, ModelTurn, ToolSpec, Turn, UserTurn
from app.ai.evidence import Pack, explanation_pack, report_pack
from app.ai.validate import REF_PATTERN, all_text, validate, validate_output
from app.core.config import get_settings
from app.core.ratelimit import RequestLimiter
from app.models import AiOutput, Alert, User
from app.schemas.ai import AiResult, AiText, Citation
from app.schemas.alerts import AlertOut
from app.services import alerts as alert_service

log = logging.getLogger(__name__)

TEMPLATE = "template"
NO_KEY = "AI is not set up on this server, so this is the standard text built from the evidence."
CAP_REACHED = "Today's AI limit for this company is used up, so this is the standard text."

ai_limiter = RequestLimiter(get_settings().ai_requests_per_minute)


class RateLimited(Exception):
    def __init__(self, retry_after: int, message: str):
        super().__init__(message)
        self.retry_after = retry_after


def used_today(db: Session, company_id: int) -> int:
    return db.scalar(
        select(func.count()).where(
            AiOutput.company_id == company_id,
            AiOutput.called_model,
            AiOutput.created_at >= func.date_trunc("day", func.now()),
        )
    )


def cap_reached(db: Session, company_id: int) -> bool:
    return used_today(db, company_id) >= get_settings().ai_daily_cap_per_company


def take_user_slot(user: User) -> None:
    wait = ai_limiter.take(user.id)
    if wait:
        raise RateLimited(wait, f"Too many AI requests; try again in {wait} seconds")


# ---------- asking the model ----------


@dataclass
class Written:
    output: dict
    used_fallback: bool
    attempts: list[dict]
    notice: str | None = None


def checked_reply(
    llm: LLMClient,
    system: str,
    turns: list[Turn],
    pack: Pack,
    tools: list[ToolSpec] | None = None,
    first: ModelTurn | None = None,
) -> tuple[dict | None, list[dict]]:
    """The model's validated JSON, after at most one retry, or None. Raises LLMUnavailable."""
    attempts: list[dict] = []
    reply = first or llm.generate(system, turns, tools=tools, json_output=True)
    for attempt in (1, 2):
        result = validate(reply.text, pack)
        if reply.tool_calls and not reply.text:
            result.checks[0].problems.append("asked for more tools instead of answering")
        attempts.append({**result.as_dict(), "reply": reply.text[:2000]})
        if result.ok:
            return result.output, attempts
        if attempt == 1:
            turns = [*turns, reply, UserTurn(prompts.retry_message(result.problems()))]
            reply = llm.generate(system, turns, tools=tools, json_output=True)
    return None, attempts


def with_fallback(pack: Pack | Callable[[], Pack], attempt) -> Written:
    """Runs `attempt()` (which returns checked_reply's result); any failure gives the template.
    `pack` may be a function, for packs that are only complete after the attempt (answers)."""
    notice = None
    attempts: list[dict] = []
    try:
        output, attempts = attempt()
        if output is not None:
            return Written(output, False, attempts)
        notice = "The AI text did not pass the checks, so this is the standard text."
    except LLMUnavailable as error:
        notice = f"The AI is not available ({error}), so this is the standard text."
        attempts.append({"ok": False, "error": str(error)})
    if callable(pack):
        pack = pack()
    template = templates.build(pack)
    check = validate_output(template, pack)
    if not check.ok:  # a template problem is a bug: log it, still show the text
        log.warning("template for %s failed validation: %s", pack.kind, check.problems())
    attempts.append({"template": check.as_dict()})
    return Written(template, True, attempts, notice)


def store(
    db: Session, company_id: int, user: User | None, pack: Pack, written: Written, model: str,
    subject: tuple[str, int] | None,
) -> AiOutput:  # fmt: skip
    row = AiOutput(
        company_id=company_id,
        kind=pack.kind,
        subject_type=subject[0] if subject else None,
        subject_id=subject[1] if subject else None,
        prompt_version=prompts.PROMPT_VERSION,
        model=model,
        input_hash=pack.input_hash(),
        output=written.output,
        validation={"attempts": written.attempts, "used_fallback": written.used_fallback},
        used_fallback=written.used_fallback,
        called_model=True,
        created_by=user.id if user else None,
    )
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


def write_from_pack(
    db: Session, company_id: int, user: User, pack: Pack, llm: LLMClient | None, system: str,
    subject: tuple[str, int] | None,
) -> tuple[Written, AiOutput | None]:  # fmt: skip
    """Template without a client or above the daily cap; otherwise the model, checked."""
    if llm is None or cap_reached(db, company_id):
        written = Written(templates.build(pack), True, [], NO_KEY if llm is None else CAP_REACHED)
        return written, None
    take_user_slot(user)
    turns: list[Turn] = [UserTurn(prompts.evidence_message(pack.to_json()))]
    written = with_fallback(pack, lambda: checked_reply(llm, system, turns, pack))
    return written, store(db, company_id, user, pack, written, llm.model, subject)


# ---------- what the page gets ----------


def cited_codes(output: dict) -> list[str]:
    """Reference codes in the order they are first cited or mentioned."""
    codes: list[str] = []
    for point in output.get("points", []):
        codes += point.get("cites", [])
    codes += REF_PATTERN.findall(all_text(output))
    return list(dict.fromkeys(codes))


def citations(db: Session, company_id: int, output: dict) -> list[Citation]:
    """Cited records of this company, numbered; codes that are not its records are left out."""
    codes = cited_codes(output)
    found = alert_service.records_by_ref(db, company_id, codes)
    numbered = [code for code in codes if code in found]
    return [
        Citation(number=i, ref_code=code, entity_type=found[code].entity_type, id=found[code].id,
                 label=found[code].kind)  # fmt: skip
        for i, code in enumerate(numbered, 1)
    ]


def result(
    db: Session, company_id: int, kind: str, written: Written | None, row: AiOutput | None
) -> AiResult:
    output = row.output if written is None else written.output
    used_fallback = row.used_fallback if written is None else written.used_fallback
    return AiResult(
        id=row.id if row else None,
        kind=kind,
        text=AiText.model_validate(output),
        source=TEMPLATE if used_fallback else "ai",
        model=TEMPLATE if used_fallback or row is None else row.model,
        notice=written.notice if written else None,
        citations=citations(db, company_id, output),
        created_at=row.created_at if row else None,
    )


# ---------- explanations and reports ----------


def cached_explanation(db: Session, alert: Alert) -> AiResult | None:
    if alert.explanation_id is None:
        return None
    row = db.scalar(
        select(AiOutput).where(
            AiOutput.company_id == alert.company_id, AiOutput.id == alert.explanation_id
        )
    )
    return result(db, alert.company_id, "explanation", None, row) if row else None


def explain(
    db: Session, alert: Alert, user: User, llm: LLMClient | None, today: date, refresh: bool
) -> AiResult:
    """The cached AI explanation, or a new one. Only a validated AI text is cached: a template is
    cheap to rebuild, and not caching it lets AI text replace it once the model is available."""
    if not refresh:
        cached = cached_explanation(db, alert)
        if cached is not None:
            return cached
    pack = explanation_pack(db, alert, today)
    written, row = write_from_pack(
        db, alert.company_id, user, pack, llm, prompts.EXPLAIN, ("alert", alert.id)
    )
    if row is not None and not written.used_fallback:
        alert.explanation_id = row.id
        db.flush()
    return result(db, alert.company_id, "explanation", written, row)


def report(
    db: Session, alert: Alert, user: User, llm: LLMClient | None, today: date
) -> tuple[AlertOut, AiResult]:
    """An investigation report's narrative. Not cached: notes and history change."""
    pack, detail = report_pack(db, alert, today)
    written, row = write_from_pack(
        db, alert.company_id, user, pack, llm, prompts.REPORT, ("alert", alert.id)
    )
    return detail, result(db, alert.company_id, "report", written, row)
