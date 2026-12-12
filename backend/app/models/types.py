from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Numeric
from sqlalchemy.orm import MappedColumn, mapped_column

MONEY = Numeric(14, 2)


def one_of(column: str, *values: str) -> CheckConstraint:
    allowed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=f"{column}_valid")


def company_key() -> MappedColumn:
    """The owning company. Indexed through the composite indexes that start with it."""
    return mapped_column(ForeignKey("companies.id"))


def same_company(column: str, target: str, ondelete: str | None = None) -> ForeignKeyConstraint:
    """A link that must stay inside one company: (company_id, column) -> target (company_id, id).

    The database then refuses, for example, an invoice of company A that points to a party of
    company B, whatever the application does.
    """
    return ForeignKeyConstraint(
        ["company_id", column],
        [f"{target}.company_id", f"{target}.id"],
        ondelete=ondelete,
    )
