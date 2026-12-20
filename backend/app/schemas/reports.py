"""Reports: a title, the filters used, headline figures and one or more tables.

Every cell is plain text or a whole number; money is a string with two decimals and a date is
ISO text, like everywhere in the API. The column's `kind` tells the page and the CSV how to treat
it (only `text` cells are escaped against spreadsheet formulas).
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel

ReportName = Literal["sales", "purchases", "financial-summary", "suspicious"]
CellKind = Literal["text", "money", "date", "int"]
Cell = str | int | None


class ReportColumn(BaseModel):
    key: str
    label: str
    kind: CellKind


class ReportFigure(BaseModel):
    label: str
    value: str | int
    kind: Literal["money", "int", "text"]


class ReportSection(BaseModel):
    title: str
    columns: list[ReportColumn]
    rows: list[list[Cell]]
    # rows in the whole report; `rows` holds only the requested page when the report is paged
    total_rows: int


class Report(BaseModel):
    name: ReportName
    title: str
    company: str
    as_of: date
    # what the report was limited to, as label and text, in the order shown
    filters: list[ReportFigure]
    figures: list[ReportFigure]
    sections: list[ReportSection]
    notes: list[str]
    page: int
    page_size: int
