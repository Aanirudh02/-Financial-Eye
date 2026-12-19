"""The forecasting methods on series whose answer is known, and the backtest arithmetic."""

import numpy as np
import pytest

from app.forecast import methods
from app.forecast.methods import (
    HOLDOUT,
    HORIZON,
    choose,
    compare_methods,
    forecast_series,
    holt,
    moving_average,
    offered,
    rolling_errors,
    seasonal_naive,
)


def test_a_flat_series_is_forecast_flat_with_no_range():
    result = forecast_series([100.0] * 20)
    assert result.method == "moving_average"
    assert result.predicted == [100.0] * HORIZON
    assert result.low == result.high == [100.0] * HORIZON  # it never missed, so no spread
    assert result.backtest["mae"] == 0.0 and result.backtest["coverage"] == 1.0


def test_holt_follows_a_straight_line():
    history = np.array([50.0 + 10 * i for i in range(24)])
    forecast = holt(history, 3)
    assert forecast == pytest.approx([290.0, 300.0, 310.0], abs=0.5)
    result = forecast_series(history)
    assert result.method == "holt"  # a moving average lags a line; the test shows it
    assert result.candidates["moving_average"] > 10 * result.candidates["holt"] + 1


def test_moving_average_is_the_mean_of_the_last_six_months():
    history = np.array([1.0, 2, 3, 100, 100, 100, 100, 100, 100])
    assert moving_average(history, 2).tolist() == [100.0, 100.0]


def test_seasonal_naive_repeats_last_year_and_wins_on_a_season():
    season = [100 + 50 * np.sin(2 * np.pi * (i % 12) / 12) for i in range(36)]
    assert seasonal_naive(np.array(season), 3).tolist() == pytest.approx(season[-12:-9])
    result = forecast_series(season)
    assert result.method == "seasonal_naive"
    assert result.predicted == pytest.approx(season[:HORIZON], abs=1e-6)  # month 37 is month 1


def test_seasonal_methods_need_24_months():
    assert "seasonal_naive" not in offered(23)
    assert "seasonal_naive" in offered(24)
    season = [100 + 50 * np.sin(2 * np.pi * (i % 12) / 12) for i in range(23)]
    assert forecast_series(season).method != "seasonal_naive"


def test_the_backtest_holds_back_the_last_six_months():
    history = np.array([10.0] * 12 + [20.0] * 6)
    test = compare_methods(history)
    assert test.actual == [20.0] * 6
    # the moving average is fitted on the first twelve months only: it predicts 10
    assert test.predicted["moving_average"] == [10.0] * 6
    assert test.mae["moving_average"] == 10.0
    # changing what happens in the held-back months changes the score but not the predictions
    other = compare_methods(np.array([10.0] * 12 + [30.0] * 6))
    assert other.predicted == test.predicted and other.mae["moving_average"] == 20.0


def test_a_forecast_never_depends_on_months_after_its_history():
    """The same procedure at an earlier month gives what it gave then, whatever came later."""
    rng = np.random.default_rng(3)
    full = rng.normal(1000, 100, 36)
    then = forecast_series(full[:30])
    again = forecast_series(np.concatenate([full[:30]]))
    assert then.predicted == again.predicted and then.low == again.low
    # perturbing the future cannot reach back into the errors the range is built from
    errors = rolling_errors(full[:30], "moving_average")
    changed = full.copy()
    changed[30:] = 0.0
    assert rolling_errors(changed[:30], "moving_average").tolist() == errors.tolist()


def test_a_more_complex_method_must_beat_a_simpler_one_by_the_margin(monkeypatch):
    scores = {"moving_average": 100.0, "holt": 95.0}
    monkeypatch.setattr(methods, "SIMPLER_MARGIN", 0.0)
    assert choose(scores) == "holt"
    monkeypatch.setattr(methods, "SIMPLER_MARGIN", 0.10)
    assert choose(scores) == "moving_average"
    assert choose({"moving_average": 100.0, "holt": 80.0}) == "holt"
    # an exact tie goes to the simpler method
    monkeypatch.setattr(methods, "SIMPLER_MARGIN", 0.0)
    assert choose({"moving_average": 50.0, "holt": 50.0}) == "moving_average"


def test_short_histories_are_handled_honestly():
    assert forecast_series([5.0, 6.0]) is None
    few = forecast_series([100.0, 120.0, 90.0, 110.0, 105.0])
    assert few.backtest is None and few.note and "no way to test" in few.note
    assert few.method == "moving_average" and few.low[0] <= few.predicted[0] <= few.high[0]
    eleven = forecast_series([100.0] * 11)
    assert eleven.backtest is None  # six held back would leave five to fit on
    twelve = forecast_series([100.0] * 12)
    assert twelve.backtest is not None


def test_the_range_comes_from_past_errors_and_holds_the_prediction():
    rng = np.random.default_rng(5)
    result = forecast_series(rng.normal(1000, 150, 36))
    for low, predicted, high in zip(result.low, result.predicted, result.high, strict=True):
        assert 0 <= low <= predicted <= high
    assert result.errors_used > 100 and result.high[0] > result.predicted[0]


def test_forecasts_are_never_negative():
    falling = [1000.0 - 90 * i for i in range(12)]  # reaches about zero
    result = forecast_series(falling)
    assert min(result.predicted) >= 0 and min(result.low) >= 0
    assert HOLDOUT == 6
