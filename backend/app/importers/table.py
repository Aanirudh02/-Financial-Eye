"""Read an uploaded CSV or Excel file into rows of text-keyed cells, with safety limits."""

import csv
import io
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePath

from openpyxl import load_workbook

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20_000
MAX_UNZIPPED_BYTES = 100 * 1024 * 1024  # an .xlsx is a zip; refuse "zip bombs"
EXTENSIONS = (".csv", ".xlsx")


class FileError(Exception):
    """The file as a whole cannot be read; no row is imported."""


@dataclass(frozen=True)
class RowError:
    row: int | None  # spreadsheet row number: the header is row 1
    column: str | None
    message: str

    def as_dict(self) -> dict:
        return {"row": self.row, "column": self.column, "message": self.message}


@dataclass(frozen=True)
class SourceRow:
    number: int
    values: dict[str, object]  # str for CSV; str, int, float, datetime for Excel


def header_name(value: object) -> str:
    return str(value or "").strip().lower().replace(" ", "_")


def read_table(file_name: str, content: bytes, columns: list[str]) -> list[SourceRow]:
    """Rows with at least one non-blank cell, keyed by the expected column names."""
    if len(content) > MAX_FILE_BYTES:
        raise FileError(f"The file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB")
    extension = PurePath(file_name).suffix.lower()
    if extension not in EXTENSIONS:
        raise FileError("Upload a .csv or .xlsx file")
    raw_rows = _xlsx_rows(content) if extension == ".xlsx" else _csv_rows(content)

    header = next(raw_rows, None)
    if header is None:
        raise FileError("The file is empty")
    names = [header_name(cell) for cell in header]
    duplicated = sorted({n for n in names if n and names.count(n) > 1})
    if duplicated:
        raise FileError(f"Columns appear more than once: {', '.join(duplicated)}")
    missing = [column for column in columns if column not in names]
    if missing:
        raise FileError(
            f"Missing columns: {', '.join(missing)}. "
            "Download the template to see the expected columns."
        )
    positions = {column: names.index(column) for column in columns}

    rows = []
    for number, cells in enumerate(raw_rows, start=2):
        if all(_is_blank(cell) for cell in cells):
            continue
        if len(rows) == MAX_ROWS:
            raise FileError(
                f"The file has more than {MAX_ROWS:,} rows; split it into smaller files"
            )
        values = {
            column: cells[index] if index < len(cells) else None
            for column, index in positions.items()
        }
        rows.append(SourceRow(number, values))
    if not rows:
        raise FileError("The file has a header but no data rows")
    return rows


def _is_blank(cell: object) -> bool:
    return cell is None or (isinstance(cell, str) and not cell.strip())


def _csv_rows(content: bytes) -> Iterator[list[str]]:
    if b"\x00" in content:
        raise FileError("This does not look like a CSV file")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")  # CSV saved by older Excel
    return iter(csv.reader(io.StringIO(text, newline="")))


def _xlsx_rows(content: bytes) -> Iterator[tuple]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNZIPPED_BYTES:
                raise FileError("The Excel file is too large when unpacked")
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except FileError:
        raise
    except Exception as error:  # openpyxl raises many types for damaged files
        raise FileError("This does not look like a valid .xlsx file") from error
    return workbook.worksheets[0].iter_rows(values_only=True)
