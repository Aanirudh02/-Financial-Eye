from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from sqlalchemy import select

from app.api.deps import CompanyScope, CompanyWriter, DbSession, Sessions
from app.api.pagination import Page, Paging, paginate
from app.ml.params import DetectionParams
from app.ml.runner import RunInProgress, execute_run, start_run
from app.models import DetectionRun
from app.schemas.detection import DetectionRunOut, DetectionSummary
from app.services import audit

router = APIRouter(prefix="/detection", tags=["detection"])


def run_out(run: DetectionRun) -> DetectionRunOut:
    params = dict(run.params or {})
    summary = params.pop("summary", None)
    return DetectionRunOut(
        id=run.id,
        status=run.status,
        started_at=run.started_at,
        finished_at=run.finished_at,
        records_scored=run.records_scored,
        alerts_raised=run.alerts_raised,
        error=run.error,
        summary=DetectionSummary.model_validate(summary) if summary else None,
        params=params,
    )


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
def start(
    db: DbSession, ctx: CompanyWriter, background: BackgroundTasks, sessions: Sessions
) -> DetectionRunOut:
    """Start a run for the current company. It works in the background; poll
    GET /detection/runs/{id}."""
    params = DetectionParams()
    try:
        run = start_run(db, ctx.company_id, params)
    except RunInProgress as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    audit.record(db, ctx.company_id, ctx.user, "detection.started", audit.DETECTION_RUN, run.id)
    db.commit()
    background.add_task(execute_run, sessions, ctx.company_id, run.id, params)
    return run_out(run)


@router.get("/runs")
def list_runs(db: DbSession, ctx: CompanyScope, paging: Paging) -> Page[DetectionRunOut]:
    statement = (
        select(DetectionRun)
        .where(DetectionRun.company_id == ctx.company_id)
        .order_by(DetectionRun.id.desc())
    )
    rows, total = paginate(db, statement, paging)
    return Page(
        items=[run_out(row) for row in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: DbSession, ctx: CompanyScope) -> DetectionRunOut:
    run = db.scalar(
        select(DetectionRun).where(
            DetectionRun.company_id == ctx.company_id, DetectionRun.id == run_id
        )
    )
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return run_out(run)
