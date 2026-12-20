"""A report as a CSV file.

Text that comes from the books (party names, invoice numbers, reasons, the company's name) is
data typed by someone, and a spreadsheet runs a cell that starts with `=`, `+`, `-` or `@` as a
formula. `safe_text` puts an apostrophe in front of such cells, so an export never carries a
formula, whoever wrote the original record. Money, dates and counts are written by us and are not
changed.

The file starts with a byte-order mark so Excel opens it as UTF-8. A report with one table (the
registers and the flagged transactions) is written as a plain table, one header row and one row
per record, so it can be read by other tools; the summary, which has several tables, is written
as titled blocks.
"""

import csv
import io
import re

from app.schemas.reports import Report, ReportColumn, ReportFigure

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


def file_name(report: Report, company_code: str) -> str:
    """A name that is safe in a header whatever the company code contains."""
    code = re.sub(r"[^A-Za-z0-9_-]", "", company_code) or "company"
    return f"{report.name}_{code}_{report.as_of.isoformat()}.csv"
