"""Forecasting methods for one monthly series, in plain NumPy.

Everything here is a function of the history it is given and nothing else, so a forecast made "as
of" a past month can never see later months (tests/test_forecast_methods.py checks this).

Three methods compete for each series:
- moving average: the mean of the last six months, held flat;
- Holt's linear trend: a smoothed level and a smoothed slope (its two smoothing weights are fitted
  to the history);
- seasonal naive: the same month a year ago. Only offered with 24 or more months, so that a season
  has been seen twice.

The method with the lowest mean absolute error over the last six months wins, and ties go to the
simpler method. The range is not a formula: it comes from the errors the chosen method actually
made on the series' own past (rolling origin), so a hard-to-predict series gets a wide range.
"""

from dataclasses import dataclass, field

import numpy as np

HORIZON = 6
HOLDOUT = 6  # months held back to compare methods
SEASON = 12
SEASONAL_FROM = 24  # months of history needed before seasonal naive is offered
MIN_MONTHS = 3  # fewer than this: no forecast at all
BACKTEST_FROM = 12  # months needed to hold six back and still fit on six
LOW_Q, HIGH_Q = 0.05, 0.95  # measured: about three months in four fall inside (docs/FORECASTING.md)
MIN_ERRORS = 8  # fewer past errors than this: the range comes from the spread of the history
MA_WINDOW = 6
SIMPLER_MARGIN = 0.3  # how much better (as a share of the error) a more complex method must be

ALPHAS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
BETAS = (0.05, 0.1, 0.2, 0.3, 0.5)

METHOD_LABELS = {
    "moving_average": "Moving average (last 6 months)",
    "holt": "Holt's linear trend",
    "seasonal_naive": "Same month last year",
}
# simplest first: ties go to the earlier one
ORDER = ("moving_average", "holt", "seasonal_naive")


def moving_average(history: np.ndarray, horizon: int) -> np.ndarray:
    window = history[-MA_WINDOW:]
    return np.full(horizon, float(window.mean()))


def seasonal_naive(history: np.ndarray, horizon: int) -> np.ndarray:
    if len(history) < SEASON:
        raise ValueError("seasonal naive needs a year of history")
    last_year = history[-SEASON:]
    return np.array([last_year[k % SEASON] for k in range(horizon)], dtype=float)


def holt(history: np.ndarray, horizon: int) -> np.ndarray:
    """Every pair of smoothing weights is tried at once; the pair with the smallest squared
    one-step error on the history sets the level and the slope."""
    if len(history) < 3:
        return moving_average(history, horizon)
    alpha, beta = (grid.ravel() for grid in np.meshgrid(ALPHAS, BETAS))
    steps = min(3, len(history) - 1)
    level = np.full(alpha.shape, float(history[0]))
    trend = np.full(alpha.shape, float((history[steps] - history[0]) / steps))
    squared = np.zeros(alpha.shape)
    for value in history[1:]:
        expected = level + trend
        squared += (value - expected) ** 2
        new_level = alpha * value + (1 - alpha) * expected
        trend = beta * (new_level - level) + (1 - beta) * trend
        level = new_level
    best = int(np.argmin(squared))  # the first of equals: the lowest alpha, then beta
    ahead = np.arange(1, horizon + 1)
    return np.maximum(level[best] + ahead * trend[best], 0.0)


FUNCTIONS = {"moving_average": moving_average, "holt": holt, "seasonal_naive": seasonal_naive}


def offered(months: int) -> tuple[str, ...]:
    """The methods that may compete for a series with this many months of history."""
    if months >= SEASONAL_FROM:
        return ORDER
    return tuple(name for name in ORDER if name != "seasonal_naive")


def predict(method: str, history: np.ndarray, horizon: int) -> np.ndarray:
    return np.maximum(FUNCTIONS[method](history, horizon), 0.0)


@dataclass
class Backtest:
    """Each method's forecast of the last six months, made from the months before them."""

    actual: list[float]
    predicted: dict[str, list[float]]
    mae: dict[str, float]


def compare_methods(history: np.ndarray, holdout: int = HOLDOUT) -> Backtest:
    """Fit every method on all but the last `holdout` months and score it on those months.

    The seasonal method is offered by the length of the whole history, not of the part it is fitted
    on, so that the choice does not depend on how the split falls."""
    train, actual = history[:-holdout], history[-holdout:]
    predicted, mae = {}, {}
    for method in offered(len(history)):
        forecast = predict(method, train, holdout)
        predicted[method] = [float(v) for v in forecast]
        mae[method] = float(np.abs(forecast - actual).mean())
    return Backtest([float(v) for v in actual], predicted, mae)


def choose(scores: dict[str, float]) -> str:
    """The method with the lowest error, but a more complex one must beat a simpler one by
    SIMPLER_MARGIN: six months are few, and a lucky fit should not replace a plain average."""
    best = next(name for name in ORDER if name in scores)
    for name in ORDER:
        if name in scores and scores[name] < scores[best] * (1 - SIMPLER_MARGIN) - 1e-9:
            best = name
    return best


def rolling_errors(history: np.ndarray, method: str, horizon: int = HORIZON) -> np.ndarray:
    """Errors (actual minus predicted) the method would have made at every earlier origin, one per
    month that had happened by the end of the history, for up to `horizon` months ahead."""
    start = SEASON if method == "seasonal_naive" else MA_WINDOW
    errors = []
    for origin in range(start, len(history)):
        steps = min(horizon, len(history) - origin)
        forecast = predict(method, history[:origin], steps)
        errors.extend(history[origin : origin + steps] - forecast)
    return np.array(errors, dtype=float)


def spread(errors: np.ndarray, history: np.ndarray) -> tuple[float, float]:
    """How far below and above the forecast actual months have tended to fall (both >= 0)."""
    if len(errors) >= MIN_ERRORS:
        below, above = np.quantile(errors, [LOW_Q, HIGH_Q])
        return max(-float(below), 0.0), max(float(above), 0.0)
    sigma = float(history.std()) if len(history) > 1 else 0.3 * float(abs(history.mean()))
    return 1.28 * sigma, 1.28 * sigma


@dataclass
class SeriesForecast:
    method: str
    months_of_history: int
    predicted: list[float]
    low: list[float]
    high: list[float]
    # the last six months as the method would have forecast them from the months before; None
    # when the history is too short to hold six months back
    backtest: dict | None
    note: str | None = None
    errors_used: int = 0
    candidates: dict[str, float] = field(default_factory=dict)


def _range(predicted: np.ndarray, below: float, above: float) -> tuple[list[float], list[float]]:
    low = np.maximum(predicted - below, 0.0)
    return [float(v) for v in low], [float(v) for v in predicted + above]


def forecast_series(
    history: list[float] | np.ndarray, horizon: int = HORIZON
) -> SeriesForecast | None:
    """Forecast the months after `history`. None when there are fewer than three months."""
    y = np.asarray(history, dtype=float)
    months = len(y)
    if months < MIN_MONTHS:
        return None
    if months < BACKTEST_FROM:
        predicted = predict("moving_average", y, horizon)
        below, above = spread(np.array([]), y)
        low, high = _range(predicted, below, above)
        return SeriesForecast(
            "moving_average", months, [float(v) for v in predicted], low, high, None,
            note=f"Only {months} months of history: a flat average, with no way to test it.",
        )  # fmt: skip

    test = compare_methods(y)
    method = choose(test.mae)
    predicted = predict(method, y, horizon)
    errors = rolling_errors(y, method, horizon)
    below, above = spread(errors, y)
    low, high = _range(predicted, below, above)

    # what the same procedure would have said six months ago, from the months before them
    earlier = y[:-HOLDOUT]
    earlier_forecast = np.array(test.predicted[method])
    if len(earlier) >= BACKTEST_FROM:
        earlier_errors = rolling_errors(earlier, method, HOLDOUT)
    else:
        earlier_errors = np.array([])
    e_below, e_above = spread(earlier_errors, earlier)
    e_low, e_high = _range(earlier_forecast, e_below, e_above)
    actual = np.array(test.actual)
    inside = (actual >= np.array(e_low) - 1e-9) & (actual <= np.array(e_high) + 1e-9)
    total = float(np.abs(actual).sum())
    backtest = {
        "actual": test.actual,
        "predicted": test.predicted[method],
        "low": e_low,
        "high": e_high,
        "mae": test.mae[method],
        "wape": (test.mae[method] * HOLDOUT / total) if total > 0 else None,
        "coverage": float(inside.mean()),
        "candidates": {
            name: {"mae": test.mae[name], "predicted": test.predicted[name]} for name in test.mae
        },
    }
    return SeriesForecast(
        method, months, [float(v) for v in predicted], low, high, backtest,
        errors_used=len(errors), candidates=dict(test.mae),
    )  # fmt: skip
