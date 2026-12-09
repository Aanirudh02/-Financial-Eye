"""Parse one row's cells, collecting every problem instead of stopping at the first."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.importers.table import RowError, SourceRow

MAX_TEXT = 500
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y")
_NUMBER_NOISE = re.compile(r"[,\s₹]|^(rs\.?|inr)", re.IGNORECASE)


class Row:
    def __init__(self, source: SourceRow):
        self.number = source.number
        self.values = source.values
        self.errors: list[RowError] = []

    @property
    def ok(self) -> bool:
        return not self.errors

    def error(self, column: str | None, message: str) -> None:
        self.errors.append(RowError(self.number, column, message))

    def text(self, column: str, required: bool = True, max_length: int = MAX_TEXT) -> str | None:
        value = self.values.get(column)
        if isinstance(value, float) and value.is_integer():
            value = int(value)  # Excel stores 1001 as 1001.0
        text = "" if value is None else str(value).strip()
        if not text:
            if required:
                self.error(column, "is required")
            return None
        if len(text) > max_length:
            self.error(column, f"is longer than {max_length} characters")
            return None
        return text

    def choice(
        self, column: str, options: tuple[str, ...], aliases: dict[str, str] | None = None
    ) -> str | None:
        text = self.text(column)
        if text is None:
            return None
        key = text.lower()
        value = (aliases or {}).get(key, key)
        if value not in options:
            self.error(column, f"'{text}' is not one of: {', '.join(options)}")
            return None
        return value

    def date(self, column: str) -> date | None:
        value = self.values.get(column)
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        text = self.text(column)
        if text is None:
            return None
        for fmt in DATE_FORMATS:
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
        self.error(column, f"'{text}' is not a date; use YYYY-MM-DD or DD/MM/YYYY")
        return None

    def decimal(
        self,
        column: str,
        places: int,
        *,
        required: bool = True,
        default: Decimal | None = None,
        minimum: Decimal | None = None,
        maximum: Decimal | None = None,
        positive: bool = False,
    ) -> Decimal | None:
        raw = self.values.get(column)
        if isinstance(raw, bool):
            raw = str(raw)
        if isinstance(raw, int | float):
            value = Decimal(str(round(raw, 9)))  # drop binary float noise from Excel formulas
        else:
            text = self.text(column, required=required and default is None)
            if text is None:
                return default
            try:
                value = Decimal(_NUMBER_NOISE.sub("", text))
            except InvalidOperation:
                self.error(column, f"'{text}' is not a number")
                return None
        if not value.is_finite():
            self.error(column, "is not a number")
            return None
        try:
            exact = value == value.quantize(Decimal(10) ** -places)
        except InvalidOperation:  # too many digits to represent
            self.error(column, "is too large")
            return None
        if not exact:
            self.error(column, f"has more than {places} decimal places")
            return None
        if positive and value <= 0:
            self.error(column, "must be greater than 0")
            return None
        if minimum is not None and value < minimum:
            self.error(column, f"must be at least {minimum}")
            return None
        if maximum is not None and value > maximum:
            self.error(column, f"must be at most {maximum}")
            return None
        return value.quantize(Decimal(10) ** -places)
