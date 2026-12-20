"""Cash in and cash out, built from the bottom up.

Two parts are added for each month:
- the known part: every open invoice is expected on its due date plus that party's usual delay (the
  average days past due over its settled invoices, as on the party's profile; the side's average
  when the party has fewer than three settled invoices);
- the future part: the forecast of invoices not yet issued, spread over the following months by the
  company's usual collection pattern.

The first forecast month starts at `as_of`: it holds only the cash still to come in that month.
Open invoices that are more than 90 days past even their expected day are not counted; their total
is reported, because they are probably in dispute or forgotten rather than about to be paid.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from app.forecast.books import PATTERN_LAGS, Books, month_index

LONG_OVERDUE_DAYS = 90


@dataclass
class SideForecast:
    """One side (receipts or payments) month by month."""

    kind: str  # "sales" (cash in) or "purchase" (cash out)
    known: list[float]
    future: list[float]
    excluded: float = 0.0  # open and long past the expected day: not counted
    excluded_count: int = 0
    open_count: int = 0
    pattern: list[float] | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def total(self) -> list[float]:
        return [k + f for k, f in zip(self.known, self.future, strict=True)]


def side_forecast(
    books: Books,
    kind: str,
    cutoff: date,
    start: date,
    invoicing: list[float],
    horizon: int,
) -> SideForecast:
    """`invoicing[i]` is the forecast of invoices issued in the i-th month from `start`. Part of
    the first month may already be issued by the cutoff; only the rest is future."""
    first = month_index(start)
    delays = books.delays(cutoff, kind)
    known = [0.0] * horizon
    excluded, excluded_count, open_count = 0.0, 0, 0
    for invoice, balance in books.open_balances(cutoff, kind):
        open_count += 1
        expected = invoice.due + timedelta(days=round(delays.for_party(invoice.party_id)))
        if (cutoff - expected).days > LONG_OVERDUE_DAYS:
            excluded += balance
            excluded_count += 1
            continue
        slot = max(month_index(expected) - first, 0)  # already late: expected soon
        if slot < horizon:
            known[slot] += balance

    pattern = books.collection_pattern(cutoff, kind)
    future = [0.0] * horizon
    notes: list[str] = []
    if pattern is None:
        notes.append("Too little history to learn when new invoices get paid.")
    else:
        issued = books.invoiced_between(start, cutoff, kind) if cutoff >= start else 0.0
        coming = [max(invoicing[0] - issued, 0.0), *invoicing[1:horizon]]
        for month in range(horizon):
            future[month] = sum(
                coming[i] * pattern[month - i] for i in range(month + 1) if month - i < PATTERN_LAGS
            )
    return SideForecast(kind, known, future, excluded, excluded_count, open_count, pattern, notes)
