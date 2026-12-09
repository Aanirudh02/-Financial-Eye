from sqlalchemy import CheckConstraint, Numeric

MONEY = Numeric(14, 2)


def one_of(column: str, *values: str) -> CheckConstraint:
    allowed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=f"{column}_valid")
