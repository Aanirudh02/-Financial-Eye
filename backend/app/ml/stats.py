"""Small helpers shared by the rule modules."""

import numpy as np
import pandas as pd
from scipy.stats import poisson

ROBUST_Z = 0.6745


def day(value: pd.Timestamp) -> str:
    return value.strftime("%Y-%m-%d")


def robust_z(value: float, history: np.ndarray) -> tuple[float | None, float, float]:
    """(z, median, MAD). z is None when MAD is zero: then only the ratio to the median counts."""
    median = float(np.median(history))
    mad = float(np.median(np.abs(history - median)))
    if mad == 0:
        return None, median, mad
    return ROBUST_Z * (value - median) / mad, median, mad


def bursts(
    dates: pd.Series,
    window_days: int,
    min_count: int,
    rate_multiple: float,
    min_history: int,
    max_chance: float | None = None,
) -> tuple[dict[int, tuple[int, pd.Timestamp]], float]:
    """Positions (in date order) that sit in a window holding at least `min_count` records and
    `rate_multiple` times the usual count, with the size of the biggest such window and its first
    day; and the usual count per window, from the whole span of activity.

    With `max_chance`, the count must also be one that a party with that usual rate would reach
    by chance less often than that (a Poisson tail): a busy party needs more than a quiet one."""
    window = pd.Timedelta(days=window_days - 1)
    dates = dates.reset_index(drop=True)
    span_days = max((dates.iloc[-1] - dates.iloc[0]).days + 1, window_days)
    usual = len(dates) * window_days / span_days
    threshold = max(min_count, rate_multiple * usual)
    if max_chance is not None:
        threshold = max(threshold, int(poisson.isf(max_chance, usual)) + 1)
    in_burst: dict[int, tuple[int, pd.Timestamp]] = {}
    end = 0
    for start in range(len(dates)):
        end = max(end, start)
        while end + 1 < len(dates) and dates[end + 1] - dates[start] <= window:
            end += 1
        count = end - start + 1
        if count >= threshold and start >= min_history:
            for k in range(start, end + 1):
                if k not in in_burst or in_burst[k][0] < count:
                    in_burst[k] = (count, dates[start])
    return in_burst, usual
