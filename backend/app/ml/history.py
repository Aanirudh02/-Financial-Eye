"""What detection would have said at the time.

Rules look both ways in time: a burst flags its first records because of the later ones. That is
right for today's alerts, but a model that learns from the past must not see the future of its
examples. So each month's records are assessed on the books as they stood a few days after that
month ended, by an Isolation Forest fitted only on records dated before the month.

What this cannot show: findings that appear long after a record's month, such as a customer who
begins to pay late (the invoice is settled, and the delay known, months later).
"""

import pandas as pd

from app.ml.detectors import Assessment, assess
from app.ml.frames import Frames, as_of
from app.ml.params import DetectionParams

Key = tuple[str, int]
# a week after the month's end: the 7-day windows of its last records are complete
GRACE_DAYS = 7


def month_view(frames: Frames, month: pd.Period) -> Frames:
    """The books as a reviewer of `month` saw them."""
    return as_of(frames, month.end_time.normalize() + pd.Timedelta(days=GRACE_DAYS))


def keys_of_month(frames: Frames, month: pd.Period) -> set[Key]:
    keys: set[Key] = set()
    for entity, frame, column in (
        ("invoice", frames.invoices, "invoice_date"),
        ("payment", frames.payments, "payment_date"),
    ):
        if not frame.empty:
            inside = frame[column].dt.to_period("M") == month
            keys |= {(entity, int(i)) for i in frame["id"][inside]}
    return keys


def replay_month(
    frames: Frames,
    params: DetectionParams,
    month: pd.Period,
    fit_before: pd.Timestamp | None = None,
) -> tuple[set[Key], Assessment]:
    """The month's records, and the assessment made right after it."""
    view = month_view(frames, month)
    fit_before = min(fit_before or month.start_time, month.start_time)
    return keys_of_month(view, month), assess(view, params, fit_before, month.start_time)
