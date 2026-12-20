from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from sqlalchemy import select

from app.api.deps import (
    CompanyAdmin,
    CompanyContext,
    CompanyScope,
    CompanyWriter,
    DbSession,
    Sessions,
)
from app.api.limits import DetectionLimit
from app.api.pagination import Page, Paging, paginate
from app.ml import supervised
from app.ml.feedback import counts_by_code
from app.ml.params import STANDARD_WEIGHTS, DetectionParams
from app.ml.runner import RunInProgress, execute_run, start_run
from app.ml.training import CHECK_SHARE, closed_cases
from app.models import DetectionRun, MlModel
from app.schemas.detection import (
    CaseCounts,
    DetectionRunOut,
    DetectionSummary,
    ModelMetrics,
    ModelsOut,
    ModelVersionOut,
    SignalWeight,
)
from app.services import audit, model_versions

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
        model_versions={k: v["version"] for k, v in (run.model_versions or {}).items()},
    )


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
def start(
    db: DbSession,
    ctx: CompanyWriter,
    _limit: DetectionLimit,
    background: BackgroundTasks,
    sessions: Sessions,
) -> DetectionRunOut:
    """Start a run for the current company. It works in the background; poll
    GET /detection/runs/{id}."""
    return _start(db, ctx, background, sessions, DetectionParams())


def _start(
    db: DbSession,
    ctx: CompanyContext,
    background: BackgroundTasks,
    sessions: Sessions,
    params: DetectionParams,
) -> DetectionRunOut:
    try:
        run = start_run(db, ctx.company_id, params)
    except RunInProgress as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    audit.record(
        db, ctx.company_id, ctx.user, "detection.started", audit.DETECTION_RUN, run.id,
        **({"learning": True} if params.train else {}),
    )  # fmt: skip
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


# ---------- models ----------


def version_out(row: MlModel) -> ModelVersionOut:
    return ModelVersionOut(
        id=row.id,
        kind=row.kind,
        version=row.version,
        status=row.status,
        trained_at=row.trained_at,
        train_from=row.train_from,
        train_to=row.train_to,
        activated_at=row.activated_at,
        code_version=row.code_version,
        metrics=ModelMetrics.model_validate(row.metrics) if row.metrics else None,
        can_activate=model_versions.may_activate(row),
    )


@router.get("/models")
def get_models(db: DbSession, ctx: CompanyScope) -> ModelsOut:
    """The versions detection uses and has used, the signal weights, and how many closed cases
    there are to learn from."""
    rows = model_versions.versions(db, ctx.company_id)
    weights = [row for row in rows if row.kind == "aggregator"]
    in_use = next((r.params["weights"] for r in weights if r.status == "active"), STANDARD_WEIGHTS)
    offered = next((r.params["weights"] for r in weights if r.status == "candidate"), {})
    cases = closed_cases(db, ctx.company_id)
    counts = counts_by_code(({s.code for s in c.signals}, c.real) for c in cases)
    real = sum(c.real for c in cases)
    share = 1 - CHECK_SHARE  # the newest cases are kept back to check the result
    return ModelsOut(
        cases=CaseCounts(
            closed=len(cases),
            real=real,
            false_alarm=len(cases) - real,
            needed=round(supervised.MIN_CASES / share),
            needed_real=round(supervised.MIN_REAL / share),
            needed_false_alarm=round(supervised.MIN_FALSE / share),
        ),
        weights=[
            SignalWeight(
                code=code,
                standard=standard,
                in_use=in_use.get(code, standard),
                candidate=offered.get(code),
                closed=counts.get(code, (0, 0))[0],
                real=counts.get(code, (0, 0))[1],
            )
            for code, standard in sorted(STANDARD_WEIGHTS.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        versions=[version_out(row) for row in rows],
    )


@router.post("/models/train", status_code=status.HTTP_202_ACCEPTED)
def train_models(
    db: DbSession,
    ctx: CompanyAdmin,
    _limit: DetectionLimit,
    background: BackgroundTasks,
    sessions: Sessions,
) -> DetectionRunOut:
    """A detection run that first learns new candidate versions from the closed cases. They are
    used only after an admin switches them on."""
    params = DetectionParams(train=True, user_id=ctx.user.id)
    return _start(db, ctx, background, sessions, params)


@router.post("/models/{model_id}/activate")
def activate_model(model_id: int, db: DbSession, ctx: CompanyAdmin) -> ModelVersionOut:
    """Use this version from the next run on; also the way back to an earlier version."""
    return _switched(db, model_versions.activate, ctx, model_id)


@router.post("/models/{model_id}/switch-off")
def switch_off_model(model_id: int, db: DbSession, ctx: CompanyAdmin) -> ModelVersionOut:
    """Stop using the learned model; the signal weights set the score from the next run on."""
    return _switched(db, model_versions.switch_off, ctx, model_id)


def _switched(db: DbSession, change, ctx: CompanyContext, model_id: int) -> ModelVersionOut:
    try:
        row = change(db, ctx.company_id, model_id, ctx.user)
    except model_versions.ModelError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found")
    db.commit()
    db.refresh(row)
    return version_out(row)
