"""The investigation centre: the alert queue, one case, and what reviewers add to it."""

from datetime import date
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import select

from app.ai import service as ai_service
from app.api.deps import CompanyScope, CompanyWriter, DbSession, Llm, Today
from app.api.limits import AttachmentLimit
from app.api.pagination import Page, Paging, Sort, order_by, paginate
from app.models import Alert, AlertAttachment
from app.schemas.ai import AiResult
from app.schemas.alerts import (
    AlertLevel,
    AlertOut,
    AlertStatus,
    AlertSummary,
    AlertUpdate,
    AssigneeOut,
    AttachmentOut,
    CaseReport,
    EntityType,
    NoteCreate,
    NoteOut,
)
from app.services import alerts as service
from app.services import attachments, audit, dashboard
from app.services.parties import get_party

router = APIRouter(prefix="/alerts", tags=["alerts"])


def get_or_404(db: DbSession, company_id: int, alert_id: int, lock: bool = False) -> Alert:
    alert = service.get_alert(db, company_id, alert_id, lock=lock)
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    return alert


def _assignee_filter(value: str | None, me: int) -> dict:
    """`me`, `none` (unassigned) or a user id."""
    if value is None:
        return {}
    if value == "me":
        return {"assignee_id": me}
    if value == "none":
        return {"unassigned": True}
    if value.isdecimal():
        return {"assignee_id": int(value)}
    raise HTTPException(status_code=422, detail="assignee must be me, none or a user id")


@router.get("")
def list_alerts(
    db: DbSession,
    ctx: CompanyScope,
    paging: Paging,
    level: Annotated[list[AlertLevel] | None, Query(max_length=3)] = None,
    status: Annotated[list[AlertStatus] | None, Query(max_length=4)] = None,
    assignee: Annotated[
        str | None, Query(max_length=20, description="me, none (unassigned) or a user id")
    ] = None,
    party_id: int | None = None,
    type: Annotated[EntityType | None, Query(description="invoice or payment")] = None,
    code: Annotated[str | None, Query(max_length=40, description="A signal code")] = None,
    q: Annotated[str | None, Query(max_length=64, description="Reference of the record")] = None,
    date_from: Annotated[date | None, Query(description="Date of the flagged record")] = None,
    date_to: date | None = None,
    include_inactive: Annotated[
        bool, Query(description="Also alerts the latest run no longer flags")
    ] = False,
    sort: Sort = "-risk_score",
) -> Page[AlertSummary]:
    """The queue, strongest risk first. Cases being reviewed stay listed even when a later run
    no longer flags the record."""
    filters = service.AlertFilters(
        level=level,
        status=status,
        entity_type=type,
        party_id=party_id,
        code=code,
        q=q,
        date_from=date_from,
        date_to=date_to,
        include_inactive=include_inactive,
        **_assignee_filter(assignee, ctx.user.id),
    )
    statement = service.filtered(ctx.company_id, filters).order_by(
        order_by(sort, service.SORTABLE), Alert.id.desc()
    )
    rows, total = paginate(db, statement, paging)
    return Page(
        items=service.summaries(db, ctx.company_id, rows),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/assignees")
def list_assignees(db: DbSession, ctx: CompanyScope) -> list[AssigneeOut]:
    """Who a case can be assigned to."""
    return service.assignees(db, ctx.company_id)


def case(db: DbSession, alert: Alert, can_edit: bool) -> AlertOut:
    out = service.detail(db, alert, can_edit=can_edit)
    out.explanation = ai_service.cached_explanation(db, alert)
    return out


def _too_many(error: ai_service.RateLimited) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=str(error),
        headers={"Retry-After": str(error.retry_after)},
    )


@router.get("/{alert_id}")
def get(alert_id: int, db: DbSession, ctx: CompanyScope) -> AlertOut:
    alert = get_or_404(db, ctx.company_id, alert_id)
    return case(db, alert, can_edit=ctx.can_write)


@router.post("/{alert_id}/explain")
def explain(
    alert_id: int,
    db: DbSession,
    ctx: CompanyScope,
    llm: Llm,
    today: Today,
    refresh: Annotated[bool, Query(description="Write a new one, even if one is cached")] = False,
) -> AiResult:
    """Why the record was flagged and what to check: the cached AI text, a new one checked by the
    validator, or the standard text when AI is not set up or its text fails the checks."""
    alert = get_or_404(db, ctx.company_id, alert_id)
    try:
        out = ai_service.explain(db, alert, ctx.user, llm, today, refresh=refresh)
    except ai_service.RateLimited as error:
        raise _too_many(error) from error
    db.commit()
    return out


@router.post("/{alert_id}/report")
def report(alert_id: int, db: DbSession, ctx: CompanyScope, llm: Llm, today: Today) -> CaseReport:
    """An investigation report: facts from the database, a narrative from AI (checked) or the
    standard text."""
    alert = get_or_404(db, ctx.company_id, alert_id)
    try:
        detail, narrative = ai_service.report(db, alert, ctx.user, llm, today)
    except ai_service.RateLimited as error:
        raise _too_many(error) from error
    db.commit()
    party = None
    if detail.record is not None:
        found = get_party(db, ctx.company_id, detail.record.party.id)
        party = dashboard.party_summary(db, found, today) if found else None
    detail.can_edit = ctx.can_write
    detail.explanation = ai_service.cached_explanation(db, alert)
    return CaseReport(case=detail, party=party, narrative=narrative, generated_on=today)


@router.patch("/{alert_id}")
def update(alert_id: int, body: AlertUpdate, db: DbSession, ctx: CompanyWriter) -> AlertOut:
    """Assign, start review, resolve (with an outcome) or mark a false alarm (with a reason)."""
    alert = get_or_404(db, ctx.company_id, alert_id, lock=True)
    try:
        service.update_alert(db, alert, ctx.user, body)
    except service.AlertConflict as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except service.AlertError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    db.commit()
    return case(db, alert, can_edit=True)


@router.post("/{alert_id}/notes", status_code=status.HTTP_201_CREATED)
def add_note(alert_id: int, body: NoteCreate, db: DbSession, ctx: CompanyWriter) -> NoteOut:
    alert = get_or_404(db, ctx.company_id, alert_id)
    note = service.add_note(db, alert, body.note, ctx.user)
    db.commit()
    return NoteOut(id=note.id, note=note.note, author=ctx.user.email, created_at=note.created_at)


@router.post("/{alert_id}/attachments", status_code=status.HTTP_201_CREATED)
def upload_attachment(
    alert_id: int,
    file: Annotated[UploadFile, File(description="PDF, PNG, JPEG or CSV, up to 5 MB")],
    db: DbSession,
    ctx: CompanyWriter,
    _limit: AttachmentLimit,
) -> AttachmentOut:
    alert = get_or_404(db, ctx.company_id, alert_id)
    content = file.file.read(attachments.MAX_FILE_BYTES + 1)
    try:
        saved = attachments.store(db, alert, ctx.user.id, file.filename, content)
    except attachments.AttachmentError as error:
        code = status.HTTP_413_CONTENT_TOO_LARGE if error.too_large else 422
        raise HTTPException(status_code=code, detail=str(error)) from error
    audit.record(
        db, ctx.company_id, ctx.user, "alert.attachment_added", audit.ALERT, alert.id,
        attachment_id=saved.id, file_name=saved.file_name, size_bytes=saved.size_bytes,
    )  # fmt: skip
    db.commit()
    return AttachmentOut(
        id=saved.id,
        file_name=saved.file_name,
        content_type=saved.content_type,
        size_bytes=saved.size_bytes,
        uploaded_by=ctx.user.email,
        created_at=saved.created_at,
    )


@router.get("/{alert_id}/attachments/{attachment_id}")
def download_attachment(
    alert_id: int, attachment_id: int, db: DbSession, ctx: CompanyScope
) -> Response:
    """Always a download, never shown in the page: the type is generic and the browser is told not
    to guess a better one."""
    get_or_404(db, ctx.company_id, alert_id)
    attachment = db.scalar(
        select(AlertAttachment).where(
            AlertAttachment.company_id == ctx.company_id,
            AlertAttachment.alert_id == alert_id,
            AlertAttachment.id == attachment_id,
        )
    )
    if attachment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found")
    ascii_name = attachment.file_name.encode("ascii", "replace").decode().replace('"', "'")
    ascii_name = ascii_name.replace("\\", "_").replace("?", "_")
    return Response(
        attachment.data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; "
                f"filename*=UTF-8''{quote(attachment.file_name, safe='')}"
            ),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "private, no-store",
        },
    )
