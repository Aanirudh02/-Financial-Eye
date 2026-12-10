from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

ImportEntity = Literal["parties", "invoices", "payments", "bank-transactions"]
ImportStatus = Literal["completed", "completed_with_errors", "failed"]


class ImportRowError(BaseModel):
    row: int | None
    column: str | None
    message: str


class ImportBatchSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    file_name: str
    entity_type: ImportEntity
    status: ImportStatus
    rows_total: int
    rows_imported: int
    rows_failed: int
    uploaded_by: int
    created_at: datetime


class ImportBatchOut(ImportBatchSummary):
    errors: list[ImportRowError]
