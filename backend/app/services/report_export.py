"""A report as a CSV file or an Excel workbook.

Text that comes from the books (party names, invoice numbers, reasons, the company's name) is
data typed by someone, and a spreadsheet runs a cell that starts with `=`, `+`, `-` or `@` as a
formula. `safe_text` puts an apostrophe in front of such cells, so an export never carries a
formula, whoever wrote the original record. Money, dates and counts are written by us and are not
changed.

The file starts with a byte-order mark so Excel opens it as UTF-8. A report with one table (the
registers and the flagged transactions) is written as a plain table, one header row and one row
per record, so it can be read by other tools; the summary, which has several tables, is written
as titled blocks.

The Excel workbook has an Overview sheet (title, company, date, filters, figures, notes) and one
sheet per table. Money, dates and counts are real numbers and dates in it, so the sheet can be
summed and sorted; text cells are escaped like the CSV and also marked as text, so Excel never
reads one as a formula.
"""

import csv
import io
import re
from datetime import date
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from app.schemas.reports import Report, ReportColumn, ReportFigure

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CSV_TYPE = "text/csv; charset=utf-8"
MONEY_FORMAT = "#,##0.00"
DATE_FORMAT = "yyyy-mm-dd"
_BAD_SHEET_CHARS = re.compile(r"[\\\[\]:*?/]")  # characters Excel forbids in a sheet name

FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r", "\n")


def safe_text(value: object) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(FORMULA_STARTS) else text


def _cell(column: ReportColumn, value: object) -> object:
    if value is None:
        return ""
    return safe_text(value) if column.kind == "text" else value


def _figure(figure: ReportFigure) -> list[object]:
    return [figure.label, safe_text(figure.value) if figure.kind == "text" else figure.value]


def to_csv(report: Report) -> bytes:
    text = io.StringIO()
    out = csv.writer(text, lineterminator="\r\n")
    if len(report.sections) == 1:
        section = report.sections[0]
        out.writerow([column.label for column in section.columns])
        for row in section.rows:
            out.writerow([_cell(c, v) for c, v in zip(section.columns, row, strict=True)])
    else:
        out.writerow([report.title])
        out.writerow([safe_text(report.company)])
        out.writerow(["As of", report.as_of.isoformat()])
        for line in report.filters:
            out.writerow(_figure(line))
        out.writerow([])
        for figure in report.figures:
            out.writerow(_figure(figure))
        for section in report.sections:
            out.writerow([])
            out.writerow([section.title])
            out.writerow([column.label for column in section.columns])
            for row in section.rows:
                out.writerow([_cell(c, v) for c, v in zip(section.columns, row, strict=True)])
        out.writerow([])
        for note in report.notes:
            out.writerow([note])
    return ("\ufeff" + text.getvalue()).encode("utf-8")


def _sheet_name(title: str, taken: set[str]) -> str:
    name = _BAD_SHEET_CHARS.sub(" ", title).strip()[:31] or "Sheet"
    candidate, number = name, 1
    while candidate.lower() in taken:
        number += 1
        candidate = f"{name[: 31 - len(str(number)) - 1]} {number}"
    taken.add(candidate.lower())
    return candidate


def _put(sheet, row: int, column: int, kind: str, value: object):
    """One cell, typed by the column's kind. Text is escaped and forced to be text."""
    cell = sheet.cell(row=row, column=column)
    if value is None or value == "":
        return cell
    if kind == "money":
        cell.value = Decimal(str(value))
        cell.number_format = MONEY_FORMAT
    elif kind == "date":
        cell.value = date.fromisoformat(str(value))
        cell.number_format = DATE_FORMAT
    elif kind == "int":
        cell.value = int(value)
        cell.number_format = "0"
    else:
        cell.value = safe_text(value)
        cell.data_type = "s"  # never a formula, whatever the text says
    return cell


def to_xlsx(report: Report) -> bytes:
    workbook = Workbook()
    taken: set[str] = set()
    overview = workbook.active
    overview.title = _sheet_name("Overview", taken)
    bold = Font(bold=True)
    row = 1
    for text_, style in ((report.title, Font(bold=True, size=14)), (report.company, None)):
        _put(overview, row, 1, "text", text_).font = style or Font()
        row += 1
    _put(overview, row, 1, "text", "As of")
    _put(overview, row, 2, "date", report.as_of.isoformat())
    row += 2
    for line in report.filters:
        _put(overview, row, 1, "text", line.label).font = bold
        _put(overview, row, 2, "text", line.value)
        row += 1
    if report.filters:
        row += 1
    for figure in report.figures:
        _put(overview, row, 1, "text", figure.label)
        _put(overview, row, 2, figure.kind if figure.kind != "text" else "text", figure.value)
        overview.cell(row=row, column=2).alignment = Alignment(horizontal="right")
        row += 1
    row += 1
    for note in report.notes:
        _put(overview, row, 1, "text", note)
        row += 1
    overview.column_dimensions["A"].width = 46
    overview.column_dimensions["B"].width = 22

    for section in report.sections:
        sheet = workbook.create_sheet(_sheet_name(section.title, taken))
        for index, column in enumerate(section.columns, start=1):
            head = sheet.cell(row=1, column=index, value=column.label)
            head.font = bold
            if column.kind in ("money", "int"):
                head.alignment = Alignment(horizontal="right")
        for number, values in enumerate(section.rows, start=2):
            for index, (column, value) in enumerate(zip(section.columns, values, strict=True), 1):
                _put(sheet, number, index, column.kind, value)
        for index, column in enumerate(section.columns, start=1):
            longest = max(
                [len(column.label)] + [len(str(r[index - 1] or "")) for r in section.rows[:200]]
            )
            sheet.column_dimensions[get_column_letter(index)].width = min(max(longest + 2, 10), 50)
        sheet.freeze_panes = "A2"
        if section.rows:
            sheet.auto_filter.ref = sheet.dimensions
    data = io.BytesIO()
    workbook.save(data)
    return data.getvalue()


def file_name(report: Report, company_code: str, extension: str = "csv") -> str:
    """A name that is safe in a header whatever the company code contains."""
    code = re.sub(r"[^A-Za-z0-9_-]", "", company_code) or "company"
    return f"{report.name}_{code}_{report.as_of.isoformat()}.{extension}"
