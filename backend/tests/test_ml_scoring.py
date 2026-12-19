"""Scoring, learned weights, the statistical detector and the evaluation metrics, on small
hand-made inputs."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from app.ml import supervised
from app.ml.detectors import Assessment
from app.ml.feedback import counts_by_code, learned_weights
from app.ml.frames import Frames
from app.ml.metrics import at_threshold, bootstrap, bootstrap_gain, pr_auc, precision_at
from app.ml.params import POINTS, STANDARD_WEIGHTS, StatParams
from app.ml.scoring import LEARNED, combine, reweigh
from app.ml.signals import Signal
from app.ml.statistical import run_statistical, stat_scores
from app.ml.training import Case, compare, split


def signal(code: str, points: int, source: str = "rule", entity_id: int = 1) -> Signal:
    return Signal("invoice", entity_id, code, source, points, code)


# ---------- metrics ----------


def test_pr_auc_and_precision_on_a_known_ranking():
    truth = np.array([1, 0, 1, 0, 0])
    score = np.array([90, 80, 70, 60, 50])
    assert pr_auc(truth, score) == pytest.approx((1 / 1 + 2 / 3) / 2)
    assert precision_at(1)(truth, score) == 1.0
    assert precision_at(2)(truth, score) == 0.5
    assert precision_at(50)(truth, score) == pytest.approx(2 / 5)  # fewer records than k


def test_precision_does_not_depend_on_the_order_of_ties():
    truth, score = np.array([1, 0, 0, 1]), np.array([80, 50, 50, 50])
    # one of the three tied records fits in the top two; a third of them are real
    assert precision_at(2)(truth, score) == pytest.approx((1 + 1 / 3) / 2)
    assert precision_at(2)(truth[::-1], score[::-1]) == precision_at(2)(truth, score)


def test_threshold_figures():
    figures = at_threshold(np.array([1, 1, 0, 0, 0]), np.array([90, 10, 80, 5, 5]), 50)
    assert figures["flagged"] == 2
    assert figures["precision"] == figures["recall"] == figures["f1"] == 0.5
    assert figures["false_positive_rate"] == pytest.approx(1 / 3)
    nothing = at_threshold(np.array([0, 0]), np.array([1, 2]), 50)
    assert nothing["precision"] == 0.0 and nothing["recall"] == 0.0


def test_a_gain_beyond_chance_has_its_whole_range_above_zero():
    rng = np.random.default_rng(1)
    truth = (rng.random(400) < 0.2).astype(float)
    good, noise = truth + rng.normal(0, 0.3, 400), rng.random(400)
    gain, low, _ = bootstrap_gain(pr_auc, truth, good, noise, draws=100)
    assert gain > 0.5 and low > 0
    # a ranking is not better than itself
    assert bootstrap_gain(pr_auc, truth, noise, noise.copy(), draws=100) == (0, 0, 0)
    low, high = bootstrap(pr_auc, truth, good, draws=100)
    assert low < pr_auc(truth, good) < high


# ---------- weights learned from closed cases ----------


def test_a_weight_stays_standard_below_twenty_closed_cases():
    cases = [({"FREQ_BURST"}, False)] * 19
    assert learned_weights(cases) == STANDARD_WEIGHTS
    assert learned_weights([]) == STANDARD_WEIGHTS


def test_a_weight_moves_towards_what_reviewers_found():
    standard = STANDARD_WEIGHTS["FREQ_BURST"]
    down = learned_weights([({"FREQ_BURST"}, False)] * 20)["FREQ_BURST"]
    assert down == round(standard / 2)  # 20 cases weigh as much as the standard
    up = learned_weights([({"FREQ_BURST"}, True)] * 60)["FREQ_BURST"]
    assert up == round((6000 + 20 * standard) / 80)
    others = learned_weights([({"FREQ_BURST"}, False)] * 20)
    assert {c: w for c, w in others.items() if c != "FREQ_BURST"} == {
        c: w for c, w in STANDARD_WEIGHTS.items() if c != "FREQ_BURST"
    }


def test_a_weight_never_silences_a_reason_or_reaches_certainty():
    cases = [({"FREQ_BURST"}, False)] * 2000 + [({"DISCOUNT_UNUSUAL"}, True)] * 2000
    weights = learned_weights(cases)
    assert weights["FREQ_BURST"] == 25 and weights["DISCOUNT_UNUSUAL"] == 97


def test_credit_is_shared_so_a_weak_signal_does_not_ride_on_a_strong_one():
    """The model flag is wrong on its own and only right beside a duplicate."""
    cases = [({"DUP_INVOICE_EXACT", "ML_ANOMALY"}, True)] * 60
    cases += [({"DUP_INVOICE_EXACT"}, True)] * 30 + [({"ML_ANOMALY"}, False)] * 30
    weights = learned_weights(cases)
    assert counts_by_code(cases)["ML_ANOMALY"] == (90, 60)  # two thirds "real" if not shared
    assert weights["ML_ANOMALY"] < STANDARD_WEIGHTS["ML_ANOMALY"]
    assert weights["DUP_INVOICE_EXACT"] >= STANDARD_WEIGHTS["DUP_INVOICE_EXACT"]


def test_unknown_codes_are_ignored():
    cases = [({"RETIRED_RULE"}, True)] * 30 + [(set(), True)] * 30
    assert learned_weights(cases) == STANDARD_WEIGHTS


def test_reweigh_moves_a_variant_by_the_same_factor():
    declared, by_tax_id = signal("RELATED_PARTY", 30), signal("RELATED_PARTY", 75)
    half = {"RELATED_PARTY": STANDARD_WEIGHTS["RELATED_PARTY"] // 2}
    assert [s.points for s in reweigh([declared, by_tax_id], half)] == [25, 38]  # 15 is lifted
    assert reweigh([declared], dict(STANDARD_WEIGHTS)) == [declared]
    assert all(points in range(25, 98) for points in POINTS.values())


# ---------- the statistical detector ----------


def books(amounts: list[float], start: str = "2025-01-06", step: int = 7) -> Frames:
    """One supplier's invoices, `step` days apart."""
    dates = pd.date_range(start, periods=len(amounts), freq=f"{step}D")
    invoices = pd.DataFrame({
        "id": range(1, len(amounts) + 1), "party_id": 1, "invoice_type": "purchase",
        "invoice_date": dates, "total": amounts,
    })  # fmt: skip
    return Frames(invoices, pd.DataFrame(), pd.DataFrame())


def test_statistical_flags_a_far_amount_after_five_records():
    params = StatParams()
    found = run_statistical(stat_scores(books([1000, 1020, 980, 1010, 990, 9000]), params), params)
    assert [(s.entity_id, s.code, s.source) for s in found] == [(6, "STAT_OUTLIER", "ml")]
    assert found[0].evidence["usual"] == 1000 and found[0].evidence["history_count"] == 5
    # too little history, a moderate rise and a fall say nothing
    for amounts in ([1000, 1020, 980, 1010, 9000], [1000, 1020, 980, 1010, 990, 1400],
                    [1000, 1020, 980, 1010, 990, 10]):  # fmt: skip
        assert run_statistical(stat_scores(books(amounts), params), params) == []


def test_statistical_compares_a_season_with_the_same_season():
    """A bill five times as high each summer: unusual in the first, normal from the third on."""
    params = StatParams()
    amounts = [1000.0 + (i % 7) * 10 for i in range(36)]
    for year in range(3):
        for month in (4, 5):
            amounts[12 * year + month] = 5000.0 + 10 * month
    dates = pd.date_range("2023-01-05", periods=36, freq="MS")
    frames = books(amounts)
    frames.invoices["invoice_date"] = dates
    flagged = {s.entity_id for s in run_statistical(stat_scores(frames, params), params)}
    assert 6 in flagged  # June 2023: the first summer after five plain months
    assert not flagged & {29, 30}  # May and June 2025


def test_statistical_uses_only_earlier_days():
    params = StatParams()
    amounts = [1000, 1020, 980, 1010, 990, 2000, 1005, 995]
    before = stat_scores(books(amounts), params)
    after = stat_scores(books([*amounts, 50_000, 60_000]), params)
    assert {k: after[k] for k in before} == before


# ---------- the model learned from closed cases ----------


def test_shap_values_add_up_to_the_models_log_odds():
    rng = np.random.default_rng(3)
    rows = rng.normal(size=(400, len(supervised.FEATURES)))
    labels = (rows[:, 0] + 0.5 * rows[:, 5] + rng.normal(0, 0.5, 400) > 0).astype(int)
    model = supervised.fit(rows, labels)
    shares = model.contributions(rows)
    chance = model.predict(rows)
    assert np.allclose(np.log(chance / (1 - chance)), model.intercept + shares.sum(axis=1))
    # against the average reviewed case: the shares of all training cases cancel out
    assert np.allclose(shares.mean(axis=0), 0)
    assert pr_auc(labels, chance) > 0.9

    again = supervised.LearnedModel.from_dict(model.as_dict(), supervised.FEATURES)
    assert np.allclose(again.predict(rows), chance)
    assert supervised.LearnedModel.from_dict(model.as_dict(), ["old_feature"]) is None


def test_the_learned_model_reorders_but_never_hides_or_overrides_the_model_cap():
    size = len(supervised.FEATURES)
    sure_no = supervised.LearnedModel(np.zeros(size), np.ones(size), np.zeros(size), -20.0)
    sure_yes = supervised.LearnedModel(np.zeros(size), np.ones(size), np.zeros(size), 20.0)
    by_rule, by_model = ("invoice", 1), ("invoice", 2)
    flagged = {
        by_rule: [signal("DUP_INVOICE_EXACT", 94)],
        by_model: [signal("ML_ANOMALY", 45, "ml", 2)],
    }
    low = supervised.rank(sure_no, 1, flagged, Assessment())
    assert {key: score for key, (score, _) in low.items()} == {by_rule: 25, by_model: 25}
    high = supervised.rank(sure_yes, 1, flagged, Assessment())
    assert high[by_rule][0] == 100 and high[by_model][0] == 74
    entry = high[by_rule][1]
    assert entry.code == LEARNED and entry.points == 0
    assert entry.evidence["model_version"] == 1
    assert supervised.rank(sure_yes, 1, {}, Assessment()) == {}


def test_enough_cases_need_both_kinds():
    assert supervised.enough(np.array([1] * 250 + [0] * 50))
    assert not supervised.enough(np.array([1] * 249 + [0] * 50))  # 299
    assert not supervised.enough(np.array([1] * 281 + [0] * 19))  # nothing to tell apart
    assert not supervised.enough(np.array([1] * 39 + [0] * 300))


# ---------- what is learned from and what is checked on ----------


def case(n: int, hours: int | None = None, pair: set[str] | None = None) -> Case:
    closed = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=n if hours is None else hours)
    return Case(("invoice", n), n % 2 == 0, closed, pd.Timestamp("2025-12-01"),
                [signal("FREQ_BURST", 61)], pair or {f"SI-{n:06d}"})  # fmt: skip


def test_the_newest_fifth_is_only_checked_on():
    train, check = split([case(n) for n in range(200)])
    assert len(train) == 160 and len(check) == 40
    assert max(c.closed_at for c in train) < min(c.closed_at for c in check)


def test_cases_closed_together_are_not_split():
    """Ten cases closed in one go at the border stay on the learning side."""
    cases = [case(n, hours=75 if 75 <= n < 85 else n) for n in range(100)]
    train, check = split(cases)
    assert len(train) == 85 and len(check) == 15
    assert max(c.closed_at for c in train) < min(c.closed_at for c in check)


def test_a_duplicate_pair_is_never_on_both_sides():
    cases = [case(n) for n in range(100)]
    cases[10] = case(10, pair={"SI-000010", "SI-000090"})
    cases[90] = case(90, pair={"SI-000090", "SI-000010"})
    _, check = split(cases)
    assert cases[90] not in check and cases[91] in check


def test_few_cases_leave_nothing_to_check_on():
    train, check = split([case(n) for n in range(15)])
    assert len(train) == 15 and check == []


def test_compare_says_when_a_new_version_is_worse():
    labels = np.array([1, 0] * 30)
    good, bad = labels.astype(float), 1 - labels.astype(float)
    assert compare(labels, good, bad)["not_worse"] is True
    worse = compare(labels, bad, good)
    assert worse["not_worse"] is False and worse["k"] == 30
    assert worse["checked_on"] == 60 and worse["checked_real"] == 30


def test_one_reason_scores_its_weight_and_agreement_raises_it():
    assert combine([signal("A", 60)]) == 60
    assert combine([signal("A", 60), signal("B", 45)]) == 78  # 1 - 0.4 x 0.55
    assert combine([signal("B", 45), signal("A", 60)]) == 78  # in any order
