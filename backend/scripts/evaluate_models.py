"""Evaluate detection over time on generated companies: train on months 1-24, score months 25-30.

Run from backend/ (about a minute; no database needed):
    .venv\\Scripts\\python -m scripts.evaluate_models --seed 42
    .venv\\Scripts\\python -m scripts.evaluate_models --seed 7 --detectors --learners
    .venv\\Scripts\\python -m scripts.evaluate_models --seed 1234 --window test   # once per phase

Seeds have fixed roles: 42 to develop, 7 to choose between methods, 1234 to report. The test window
(months 31-36) and seed 1234 are only for the final figures of a phase.

Reviews are simulated: each month an analyst closes the 20 highest alerts with the answer key as
the verdict, a month after the records. Only reviews closed by the end of month 24 are learned
from, so only alerts that ranked high have labels, as in real life. --detectors compares what each
detector adds; --learners also tries gradient boosting (and XGBoost if it is installed).
"""

import argparse

import numpy as np
import pandas as pd

from app.ml import supervised
from app.ml.feedback import learned_weights
from app.ml.metrics import at_threshold, bootstrap, bootstrap_gain, pr_auc, precision_at
from app.ml.params import LEVELS
from app.ml.scoring import combine, reweigh
from app.ml.signals import Signal
from scripts.evaluation_table import TRAIN_MONTHS, WINDOWS, build

REVIEWS_PER_MONTH = 20
LOWEST = LEVELS[-1][1]

# The score used until Phase 8: the strongest signal plus 10 for each other one
OLD_POINTS = {
    "DUP_INVOICE_EXACT": 85, "DUP_INVOICE_NEAR": 55, "DUP_PAYMENT_REF": 85,
    "DUP_PAYMENT_NEAR": 60, "AMOUNT_OUTLIER": 60, "FREQ_BURST": 45, "NEW_PARTY_LARGE": 50,
    "DISCOUNT_UNUSUAL": 45, "PRICE_VARIATION": 45, "SUPPLIER_PRICE_HIGH": 50,
    "BEHAVIOUR_SHIFT": 45, "PAYMENT_BURST": 45, "PURCHASE_UNUSUAL": 45,
}  # fmt: skip
OLD_VARIANTS = {
    ("NEAR_APPROVAL_LIMIT", 39): 30, ("NEAR_APPROVAL_LIMIT", 64): 55, ("RELATED_PARTY", 75): 65,
    ("RELATED_PARTY", 64): 50, ("RELATED_PARTY", 61): 45, ("RELATED_PARTY", 30): 30,
}  # fmt: skip


def old_score(signals: list[Signal]) -> int:
    points = []
    for s in signals:
        if s.code == "ML_ANOMALY":  # 25-45 now, 40-70 then
            points.append(40 + (s.points - 25) * 1.5)
        elif s.code != "STAT_OUTLIER":
            points.append(OLD_POINTS.get(s.code) or OLD_VARIANTS[(s.code, s.points)])
    if not points:
        return 0
    score = min(100, round(max(points) + 10 * (len(points) - 1)))
    only_model = all(s.source == "ml" for s in signals)
    return min(score, 74) if only_model else score


def simulated_reviews(table: pd.DataFrame, last_month: int) -> pd.DataFrame:
    """The alerts an analyst would have closed: the top ones of each month."""
    alerts = table[(table["month"] <= last_month) & (table["score"] >= LOWEST)]
    ranked = alerts.sort_values(["month", "score", "date", "id"],
                                ascending=[True, False, True, True])  # fmt: skip
    reviewed = ranked.groupby("month").head(REVIEWS_PER_MONTH).copy()
    reviewed["real"] = ((reviewed["y"] == 1) | (reviewed["type"] != "")).astype(int)
    return reviewed


def _spread(index: pd.Index, rows: pd.Index, values: np.ndarray) -> np.ndarray:
    """Scores for flagged records, 0 for the rest."""
    out = pd.Series(0.0, index=index)
    out.loc[rows] = values
    return out.to_numpy()


def describe(name: str, truth: np.ndarray, score: np.ndarray, months: int) -> str:
    low, high = bootstrap(pr_auc, truth, score)
    p50 = precision_at(50)
    p_low, p_high = bootstrap(p50, truth, score)
    alerts = at_threshold(truth, score, LOWEST)
    top = at_threshold(truth, score, LEVELS[0][1])
    return (
        f"{name:<26}{pr_auc(truth, score):.3f} ({low:.3f}-{high:.3f})  "
        f"{precision_at(20)(truth, score):5.0%}  {p50(truth, score):5.0%} "
        f"({p_low:.0%}-{p_high:.0%})  "
        f"{alerts['flagged'] / months:6.1f} {alerts['precision']:5.0%} {alerts['recall']:5.0%} "
        f"{alerts['f1']:.2f} {alerts['false_positive_rate']:6.2%}"
        f"  {top['flagged'] / months:5.1f} {top['precision']:5.0%} {top['recall']:5.0%}"
    )


HEADER = (
    f"{'':<26}{'PR-AUC (90% range)':<22}{'P@20':>6}  {'P@50 (90% range)':<18}"
    f"{'alerts/mo':>9} {'prec':>5} {'rec':>5} {'F1':>4} {'FPR':>6}"
    f"  {'High/mo':>7} {'prec':>5} {'rec':>5}"
)


def detector_scores(window: pd.DataFrame) -> dict[str, np.ndarray]:
    """Today's combination with other sets of detectors."""

    def combined(extra: str | None, drop: tuple[str, ...]) -> np.ndarray:
        scores = []
        for row in window.itertuples():
            signals = [s for s in row.signals if s.code not in drop]
            percentile = getattr(row, extra) if extra else 0.0
            if percentile > 97:
                points = round(25 + (percentile - 97) / 3 * 20)
                signals.append(Signal(row.entity, row.id, "ML_LOF", "ml", points, ""))
            scores.append(combine(signals) if signals else 0)
        return np.array(scores, dtype=float)

    models = ("ML_ANOMALY", "STAT_OUTLIER")
    return {
        "rules only": combined(None, models),
        "rules + forest": combined(None, ("STAT_OUTLIER",)),
        "rules + LOF": combined("lof", models),
        "rules + statistical": combined(None, ("ML_ANOMALY",)),
        "rules + forest + stat": combined(None, ()),
        "all, with LOF": combined("lof", ()),
    }


def learners(rows: np.ndarray, real: np.ndarray, new_rows: np.ndarray) -> dict[str, np.ndarray]:
    """The alternatives the logistic model was chosen over (settings tuned on seed 42)."""
    from sklearn.ensemble import HistGradientBoostingClassifier

    boosted = HistGradientBoostingClassifier(
        max_depth=3, learning_rate=0.05, max_iter=150, min_samples_leaf=10, l2_regularization=1,
        random_state=0,
    ).fit(rows, real)  # fmt: skip
    found = {"gradient boosting": boosted.predict_proba(new_rows)[:, 1]}
    try:
        from xgboost import XGBClassifier  # not a dependency: pip install xgboost-cpu to compare
    except ImportError:
        print("(XGBoost is not installed, so it is not compared)")
        return found
    model = XGBClassifier(
        max_depth=3, learning_rate=0.05, n_estimators=150, min_child_weight=1, reg_lambda=1,
        subsample=0.8, colsample_bytree=0.8, random_state=0, n_jobs=4,
    ).fit(rows, real)  # fmt: skip
    found["XGBoost"] = model.predict_proba(new_rows)[:, 1]
    return found


def evaluate(table: pd.DataFrame, window_name: str, with_detectors: bool, with_learners: bool):
    first, last = WINDOWS[window_name]
    months = last - first + 1
    table["score"] = [combine(s) if s else 0 for s in table["signals"]]
    window = table[table["month"].between(first, last) & table["y"].notna()]
    truth = window["y"].to_numpy(dtype=float)
    flagged = window[window["signals"].map(len) > 0]
    print(f"{window_name} months {first}-{last}: {len(window)} records, {int(truth.sum())} planted")

    # reviews of month 24 close in month 25: too late to learn from
    reviews = simulated_reviews(table, TRAIN_MONTHS - 1)
    real = reviews["real"].to_numpy()
    print(f"simulated reviews up to month {TRAIN_MONTHS}: {len(reviews)}, {real.sum()} real")
    weights = learned_weights(
        [({s.code for s in signals}, bool(r))
         for signals, r in zip(reviews["signals"], real, strict=True)]
    )  # fmt: skip
    scores = {
        "before (max + 10)": np.array([old_score(s) for s in window["signals"]], dtype=float),
        "signal weights": window["score"].to_numpy(dtype=float),
        "weights + reviews": np.array(
            [combine(reweigh(s, weights)) if s else 0 for s in window["signals"]], dtype=float
        ),
    }
    rows, new_rows = np.array(list(reviews["features"])), np.array(list(flagged["features"]))
    if supervised.enough(real):
        chance = supervised.fit(rows, real).predict(new_rows)
        scores["learned model"] = _spread(
            window.index, flagged.index, np.maximum(100 * chance, LOWEST)
        )
    else:
        print("learned model: not enough reviews, so the signal weights are used")

    print("\n" + HEADER)
    for name, score in scores.items():
        print(describe(name, truth, score, months))
    steps = [("signal weights", "before (max + 10)"), ("weights + reviews", "signal weights"),
             ("learned model", "signal weights")]  # fmt: skip
    if with_learners and supervised.enough(real):
        raw = {"logistic regression": chance, **learners(rows, real, new_rows)}
        print()
        for name, values in raw.items():
            scores[name] = _spread(window.index, flagged.index, values)
            low, high = bootstrap(pr_auc, truth, scores[name])
            print(f"{name:<26}{pr_auc(truth, scores[name]):.3f} ({low:.3f}-{high:.3f})")
        steps += [("gradient boosting", "logistic regression"), ("XGBoost", "gradient boosting")]
    print("\nPR-AUC gain (better beyond chance when the whole 90% range is above zero):")
    for new, old in steps:
        if new in scores and old in scores:
            gain, low, high = bootstrap_gain(pr_auc, truth, scores[new], scores[old])
            print(f"  {new:<20} over {old:<20} {gain:+.3f} ({low:+.3f} to {high:+.3f})")

    if with_detectors:
        print("\nsingle detectors, PR-AUC:")
        for name in ("isolation_forest", "lof", "statistical"):
            print(f"  {name:<20}{pr_auc(truth, window[name].to_numpy(dtype=float)):.3f}")
        print("detector sets, with the signal weights:\n" + HEADER)
        for name, score in detector_scores(window).items():
            print(describe(name, truth, score, months))

    print("\nrecall by type (planted, visible in their month):")
    final = scores.get("learned model", scores["signal weights"])
    for kind, group in window.assign(final=final)[truth == 1].groupby("type"):
        hits = int((group["final"] >= LOWEST).sum())
        print(f"  {kind or 'behaviour_shift (later)':<26}{hits:>3} / {len(group)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--size", default="large", choices=["large", "medium", "tiny"])
    parser.add_argument("--window", default="validate", choices=list(WINDOWS))
    parser.add_argument("--detectors", action="store_true", help="compare sets of detectors")
    parser.add_argument("--learners", action="store_true", help="compare learned models")
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args()
    table = build(args.seed, args.size, WINDOWS[args.window][1], args.workers, args.detectors)
    print(f"seed {args.seed}, {args.size} company, 36 months")
    evaluate(table, args.window, args.detectors, args.learners)
    print("\nThese numbers test the pipeline on planted patterns, not real-world accuracy.")


if __name__ == "__main__":
    main()
