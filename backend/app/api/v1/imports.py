import csv
import io
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile, status
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CompanyScope, CompanyWriter, DbSession
from app.api.limits import ImportLimit
from app.api.pagination import Page, Paging, paginate
from app.importers.entities import ENTITIES
from app.importers.table import MAX_FILE_BYTES
from app.models import ImportBatch
from app.schemas.imports import ImportBatchOut, ImportBatchSummary, ImportEntity
from app.services.imports import AlreadyImportedError, run_import

router = APIRouter(prefix="/imports", tags=["imports"])

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/templates/{entity}")
def template(
    entity: ImportEntity, _: CompanyScope, format: Literal["csv", "xlsx"] = "csv"
) -> Response:
    """An empty file with the expected header row."""
    columns, _prepare = ENTITIES[entity]
    name = f"{entity}_template.{format}"
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    if format == "csv":
        text = io.StringIO()
        csv.writer(text).writerow(columns)
        # the byte-order mark makes Excel open the file as UTF-8
        return Response("﻿" + text.getvalue(), media_type="text/csv", headers=headers)
    workbook = Workbook()
    workbook.active.append(columns)
    data = io.BytesIO()
    workbook.save(data)
    return Response(data.getvalue(), media_type=XLSX_TYPE, headers=headers)


@router.post("/{entity}", status_code=status.HTTP_201_CREATED)
def upload(
    entity: ImportEntity,
    file: Annotated[UploadFile, File(description=".csv or .xlsx, up to 5 MB")],
    db: DbSession,
    ctx: CompanyWriter,
    _limit: ImportLimit,
    skip_invalid: Annotated[
        bool, Form(description="Save the valid rows even if other rows have errors")
    ] = False,
) -> ImportBatchOut:
    content = file.file.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="The file is larger than 5 MB"
        )
    try:
        batch = run_import(
            db, ctx.company_id, ctx.user, entity, file.filename or "upload", content, skip_invalid
        )
        db.commit()
    except AlreadyImportedError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except IntegrityError as error:
        db.rollback()
        if "uq_import_batches_loaded_file" not in str(error.orig):
            raise
        # the same file uploaded twice at the same moment
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This file was already imported"
        ) from error
    return ImportBatchOut.model_validate(batch)


@router.get("")
def history(
    db: DbSession,
    ctx: CompanyScope,
    paging: Paging,
    entity: Annotated[ImportEntity | None, Query()] = None,
) -> Page[ImportBatchSummary]:
    statement = (
        select(ImportBatch)
        .where(ImportBatch.company_id == ctx.company_id)
        .order_by(ImportBatch.created_at.desc(), ImportBatch.id.desc())
    )
    if entity:
        statement = statement.where(ImportBatch.entity_type == entity)
    rows, total = paginate(db, statement, paging)
    return Page(
        items=[ImportBatchSummary.model_validate(row) for row in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/{batch_id}")
def get(batch_id: int, db: DbSession, ctx: CompanyScope) -> ImportBatchOut:
    batch = db.scalar(
        select(ImportBatch).where(
            ImportBatch.company_id == ctx.company_id, ImportBatch.id == batch_id
        )
    )
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import not found")
    return ImportBatchOut.model_validate(batch)
