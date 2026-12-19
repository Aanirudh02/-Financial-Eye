"""A ranking learned from a company's own closed cases: logistic regression.

It was chosen by evaluation (docs/ML_PIPELINE.md, section 8): it ranks better than the signal
weights alone once there are enough reviews, and neither scikit-learn's gradient boosting nor
XGBoost did better. Being linear it explains itself exactly: a feature's SHAP value is its
coefficient times the distance from the average reviewed case, and these add up to the score's
log-odds (features taken as independent).

The model is a handful of numbers, stored as JSON with its version; nothing is ever unpickled.
"""

from dataclasses import dataclass

import numpy as np
from sklearn.linear_model import LogisticRegression

from app.ml.anomaly import FEATURE_NAMES, INVOICE_FEATURES
from app.ml.detectors import Assessment, Key
from app.ml.params import STANDARD_WEIGHTS
from app.ml.scoring import LEARNED, LOWEST_ALERT, cap
from app.ml.signals import Signal

CODES = sorted(STANDARD_WEIGHTS)
FEATURES = [
    *CODES, "signal_count", "anomaly_percentile", "robust_z", *INVOICE_FEATURES, "is_payment",
    "is_purchase",
]  # fmt: skip
NAMES = {
    **FEATURE_NAMES,
    "signal_count": "number of reasons",
    "anomaly_percentile": "how unusual the model finds it",
    "robust_z": "distance from the usual values",
    "is_payment": "being a payment",
    "is_purchase": "being on the purchase side",
}
STRENGTH = 0.3  # inverse regularisation, tuned on the development data
# enough closed cases to learn from (docs/ENHANCEMENT_PLAN.md, section 6.5); false alarms are
# needed as well, or there is nothing to tell apart
MIN_CASES, MIN_REAL, MIN_FALSE = 300, 40, 20


def enough(labels: np.ndarray) -> bool:
    real = int(labels.sum())
    return len(labels) >= MIN_CASES and real >= MIN_REAL and len(labels) - real >= MIN_FALSE


def row(key: Key, signals: list[Signal], found: Assessment) -> list[float]:
    """The features of one flagged record, in the order of FEATURES."""
    codes = {s.code for s in signals}
    own = found.features.get(key, {})
    group = found.group.get(key, "")
    stat = found.stat.get(key)
    values = {name: float(own.get(name, 0.0)) for name in INVOICE_FEATURES}
    # a ratio: twice and half the usual amount are equally far from it
    values["amount_to_party_median"] = float(np.log(max(values["amount_to_party_median"], 0.01)))
    return [
        *(float(code in codes) for code in CODES),
        float(len(signals)),
        found.percentile.get(key, 50.0),
        min(max(stat.z, -5.0), 20.0) if stat else 0.0,
        *(values[name] for name in INVOICE_FEATURES),
        float(key[0] == "payment"),
        float(group in ("purchase_invoices", "payments_out")),
    ]


@dataclass(frozen=True)
class LearnedModel:
    mean: np.ndarray
    scale: np.ndarray
    coefficients: np.ndarray
    intercept: float

    def as_dict(self) -> dict:
        return {
            "algorithm": "logistic_regression", "strength": STRENGTH,
            "mean": self.mean.tolist(), "scale": self.scale.tolist(),
            "coefficients": self.coefficients.tolist(), "intercept": self.intercept,
        }  # fmt: skip

    @classmethod
    def from_dict(cls, stored: dict, features: list[str]) -> "LearnedModel | None":
        """None when the stored model was trained on other features than this code computes."""
        if features != FEATURES:
            return None
        return cls(np.array(stored["mean"]), np.array(stored["scale"]),
                   np.array(stored["coefficients"]), float(stored["intercept"]))  # fmt: skip

    def contributions(self, rows: np.ndarray) -> np.ndarray:
        """Each feature's share of each record's log-odds, against the average reviewed case."""
        return self.coefficients * (rows - self.mean) / self.scale

    def predict(self, rows: np.ndarray) -> np.ndarray:
        odds = self.intercept + self.contributions(rows).sum(axis=1)
        return 1 / (1 + np.exp(-np.clip(odds, -30, 30)))


def fit(rows: np.ndarray, labels: np.ndarray) -> LearnedModel:
    mean, scale = rows.mean(axis=0), rows.std(axis=0)
    scale[scale == 0] = 1.0
    model = LogisticRegression(C=STRENGTH, max_iter=2000).fit((rows - mean) / scale, labels)
    return LearnedModel(mean, scale, model.coef_[0], float(model.intercept_[0]))


def describe(name: str, value: float) -> str:
    """A feature in words. A signal that is absent can matter too, and is said to be absent."""
    if name in CODES:
        return name if value else f"no {name}"
    return NAMES.get(name, name)


def rank(
    model: LearnedModel, version: int, scored: dict[Key, list[Signal]], found: Assessment
) -> dict[Key, tuple[int, Signal]]:
    """{record: (score, the entry that explains it)} for every flagged record. A flagged record
    keeps at least the lowest level, so the model reorders the queue but hides nothing."""
    if not scored:
        return {}
    keys = list(scored)
    rows = np.array([row(key, scored[key], found) for key in keys])
    chances, shares = model.predict(rows), model.contributions(rows)
    out = {}
    for key, values, chance, share in zip(keys, rows, chances, shares, strict=True):
        score = cap(max(round(100 * float(chance)), LOWEST_ALERT), scored[key])
        top = [k for k in np.argsort(-np.abs(share))[:3] if abs(share[k]) > 1e-9]
        reasons = [
            {
                "feature": describe(FEATURES[k], values[k]),
                "value": round(float(values[k]), 2),
                "effect": "raises" if share[k] > 0 else "lowers",
                "shap_value": round(float(share[k]), 2),
            }
            for k in top
        ]
        raised = [r["feature"] for r in reasons if r["effect"] == "raises"]
        lowered = [r["feature"] for r in reasons if r["effect"] == "lowers"]
        text = f"Scored {score} by the model learned from this company's closed cases"
        text += f"; raised by {', '.join(raised)}" if raised else ""
        text += f"; lowered by {', '.join(lowered)}" if lowered else ""
        out[key] = (score, Signal(
            key[0], key[1], LEARNED, "ml", 0, text,
            {"model_version": version, "score": score, "main_influences": reasons},
        ))  # fmt: skip
    return out
