"""List conventions from docs/API_PLAN.md: page, page_size (max 100), sort."""

from collections.abc import Mapping
from typing import Annotated

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.orm import Session


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int


class PageParams(BaseModel):
    page: int
    page_size: int


def page_params(
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PageParams:
    return PageParams(page=page, page_size=page_size)


Paging = Annotated[PageParams, Depends(page_params)]

# a column name, optionally with a leading minus; checked against the allowed columns later
Sort = Annotated[str, Query(max_length=30)]


def order_by(sort: str, columns: Mapping[str, ColumnElement]) -> ColumnElement:
    """`name` sorts ascending, `-name` descending; only listed columns are accepted."""
    column = columns.get(sort.removeprefix("-"))
    if column is None:
        allowed = ", ".join(sorted(columns))
        raise HTTPException(status_code=422, detail=f"sort must be one of: {allowed}")
    return column.desc() if sort.startswith("-") else column.asc()


def paginate(db: Session, statement: Select, paging: PageParams) -> tuple[list, int]:
    total = db.scalar(select(func.count()).select_from(statement.order_by(None).subquery()))
    rows = db.scalars(
        statement.limit(paging.page_size).offset((paging.page - 1) * paging.page_size)
    ).all()
    return list(rows), total or 0


def like_pattern(text: str) -> str:
    """A LIKE pattern that matches `text` literally anywhere (use with escape='\\')."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
