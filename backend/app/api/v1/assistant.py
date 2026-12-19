"""The assistant: free-form questions about the current company, answered with read-only tools."""

from fastapi import APIRouter, HTTPException, status

from app.ai import assistant
from app.ai import service as ai_service
from app.api.deps import CompanyScope, DbSession, Llm, Today
from app.core.config import get_settings
from app.schemas.ai import AiResult, AssistantStatus, Question

router = APIRouter(prefix="/assistant", tags=["assistant"])


@router.get("/status")
def assistant_status(db: DbSession, ctx: CompanyScope, llm: Llm) -> AssistantStatus:
    """Whether questions can be asked, and how much of today's AI limit the company has used."""
    return AssistantStatus(
        available=llm is not None,
        model=llm.model if llm else None,
        used_today=ai_service.used_today(db, ctx.company_id),
        daily_cap=get_settings().ai_daily_cap_per_company,
    )


@router.post("/ask")
def ask(body: Question, db: DbSession, ctx: CompanyScope, llm: Llm, today: Today) -> AiResult:
    """An answer checked like every AI text; if it fails twice, the figures the tools found."""
    try:
        answer = assistant.ask(db, ctx.company_id, ctx.user, llm, body.question, today)
    except assistant.AssistantUnavailable as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    except ai_service.RateLimited as error:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, detail=str(error),
            headers={"Retry-After": str(error.retry_after)},
        ) from error  # fmt: skip
    db.commit()
    return answer
