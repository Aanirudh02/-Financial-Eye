import hashlib
from pathlib import PurePath

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.importers.entities import ENTITIES
from app.importers.table import FileError, RowError, read_table
from app.models import ImportBatch, User
from app.services import audit

MAX_STORED_ERRORS = 1000


class AlreadyImportedError(Exception):
    def __init__(self, batch: ImportBatch):
        self.batch = batch
        super().__init__(
            f"This file was already imported on {batch.created_at:%Y-%m-%d %H:%M} "
            f"(import #{batch.id}, {batch.rows_imported} rows)"
        )


def run_import(
    db: Session,
    company_id: int,
    user: User,
    entity: str,
    file_name: str,
    content: bytes,
    skip_invalid: bool,
) -> ImportBatch:
    """Validate the whole file, then save every valid record, or none if any row is invalid
    and `skip_invalid` is false. Always records an import batch, even when nothing is saved.
    The caller commits.
    """
    sha256 = hashlib.sha256(content).hexdigest()
    previous = db.scalar(
        select(ImportBatch).where(
            ImportBatch.company_id == company_id,
            ImportBatch.file_sha256 == sha256,
            ImportBatch.rows_imported > 0,
        )
    )
    if previous:
        raise AlreadyImportedError(previous)

    columns, prepare = ENTITIES[entity]
    rows_total, units, errors = 0, [], []
    try:
        rows = read_table(file_name, content, columns)
    except FileError as error:
        errors = [RowError(None, None, str(error))]
    else:
        rows_total = len(rows)
        prepared = prepare(db, company_id, rows)
        units, errors = prepared.units, prepared.errors

    to_save = units if not errors or skip_invalid else []
    rows_imported = sum(len(unit.rows) for unit in to_save)
    if rows_imported == 0:
        status = "failed"
    elif errors:
        status = "completed_with_errors"
    else:
        status = "completed"

    stored = [error.as_dict() for error in errors[:MAX_STORED_ERRORS]]
    if len(errors) > MAX_STORED_ERRORS:
        hidden = len(errors) - MAX_STORED_ERRORS
        stored.append({"row": None, "column": None, "message": f"{hidden} more errors not shown"})

    batch = ImportBatch(
        company_id=company_id,
        file_name=PurePath(file_name).name[:255] or "upload",
        file_sha256=sha256,
        entity_type=entity,
        status=status,
        rows_total=rows_total,
        rows_imported=rows_imported,
        rows_failed=rows_total - rows_imported,
        errors=stored,
        uploaded_by=user.id,
    )
    db.add(batch)
    db.flush()
    for unit in to_save:
        unit.save(db, batch.id)
    db.flush()
    audit.record(
        db, company_id, user, "import.finished", audit.IMPORT, batch.id,
        entity=entity, file_name=batch.file_name, status=status,
        rows_imported=rows_imported, rows_failed=batch.rows_failed,
    )  # fmt: skip
    return batch
