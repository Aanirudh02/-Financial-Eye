"""Reports and their CSV export for the current company. Any member may read and export what
they can already open one record at a time; an export is audited and limited per user."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import StringConstraints

from app.api.deps import CompanyScope, DbSession, Today, throttle
from app.api.pagination import Paging
from app.schemas.alerts import AlertLevel, EntityType
from app.schemas.reports import Report, ReportName
from app.services import audit, report_export
from app.services import reports as service

router = APIRouter(prefix="/reports", tags=["reports"])

Status = Annotated[str, StringConstraints(max_length=20)]


def report_filters(
    date_from: date | None = None,
    date_to: date | None = None,
    party_id: Annotated[int | None, Query(ge=1)] = None,
    status: Annotated[
        list[Status] | None,
        Query(max_length=6, description="Invoice status (registers) or case status (flags)"),
    ] = None,
    overdue: bool | None = None,
    level: Annotated[list[AlertLevel] | None, Query(max_length=3)] = None,
    type: Annotated[EntityType | None, Query(description="invoice or payment (flags)")] = None,
) -> service.ReportFilters:
    return service.ReportFilters(
        date_from=date_from,
        date_to=date_to,
        party_id=party_id,
        status=tuple(status or ()),
        overdue=overdue,
        level=tuple(level or ()),
        entity_type=type,
    )


Filters = Annotated[service.ReportFilters, Depends(report_filters)]


def _http_error(error: service.ReportError) -> HTTPException:
    code = 404 if isinstance(error, service.ReportNotFound) else 422
    return HTTPException(status_code=code, detail=str(error))


@router.get("/{name}")
def get_report(
    name: ReportName,
    db: DbSession,
    ctx: CompanyScope,
    today: Today,
    paging: Paging,
    filters: Filters,
) -> Report:
    """One page of the report (the registers and the flags are paged; the summary is whole)."""
    try:
        return service.build(db, ctx.company, name, filters, today, paging.page, paging.page_size)
    except service.ReportError as error:
        raise _http_error(error) from error


@router.get("/{name}/export", dependencies=[Depends(throttle(20))])
def export_report(
    name: ReportName,
    db: DbSession,
    ctx: CompanyScope,
    today: Today,
    filters: Filters,
    format: Literal["csv", "xlsx"] = "csv",
) -> Response:
    """The whole report as a CSV file or an Excel workbook (at most 20,000 rows; narrow the
    filters otherwise)."""
    try:
        report = service.build(db, ctx.company, name, filters, today, page=None, page_size=None)
    except service.ReportError as error:
        raise _http_error(error) from error
    audit.record(
        db,
        ctx.company_id,
        ctx.user,
        "report.exported",
        audit.REPORT,
        ctx.company_id,
        report=name,
        format=format,
        rows=sum(len(section.rows) for section in report.sections),
        filters={line.label: line.value for line in report.filters},
    )
    db.commit()
    file_name = report_export.file_name(report, ctx.company.code, format)
    if format == "xlsx":
        content, media_type = report_export.to_xlsx(report), report_export.XLSX_TYPE
    else:
        content, media_type = report_export.to_csv(report), report_export.CSV_TYPE
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{file_name}"',
            "Cache-Control": "no-store",
        },
    )
