"""Detection settings. Each run stores the values it used (detection_runs.params), so a result can
always be traced back to its thresholds. See docs/ML_PIPELINE.md.
"""

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class RuleParams:
    near_duplicate_invoice_days: int = 7
    near_duplicate_payment_days: int = 3
    # AMOUNT_OUTLIER: robust z-score against the party's earlier invoices of the same type
    outlier_z: float = 3.5
    outlier_min_ratio: float = 3.0  # and at least this many times the party's median
    outlier_min_history: int = 8
    # FREQ_BURST: invoices from one party inside any 7-day window
    burst_window_days: int = 7
    burst_min_count: int = 6  # 5 in a week happens by chance for busy parties
    burst_rate_multiple: float = 4.0  # times the party's usual 7-day count
    burst_min_history: int = 8
    # NEW_PARTY_LARGE
    new_party_max_history: int = 2  # fewer than 3 earlier invoices
    new_party_percentile: float = 95.0
    # parties already trading when the data starts are not "new"
    new_party_grace_days: int = 90
    # DISCOUNT_UNUSUAL: discount % far above the party's usual level
    discount_extra_points: float = 15.0
    discount_min_history: int = 5  # below this, all earlier invoices of the type are the baseline
    # PRICE_VARIATION: unit price against the item's recent median, per invoice type
    price_deviation: float = 0.30
    price_min_history: int = 5
    price_lookback_days: int = 180


@dataclass(frozen=True)
class ModelParams:
    n_estimators: int = 200
    contamination: float = 0.03
    random_state: int = 42
    min_group_size: int = 200
    min_points: int = 40
    max_points: int = 70


@dataclass(frozen=True)
class DetectionParams:
    rules: RuleParams = field(default_factory=RuleParams)
    model: ModelParams = field(default_factory=ModelParams)

    def as_dict(self) -> dict:
        return asdict(self)


POINTS = {
    "DUP_INVOICE_EXACT": 85,
    "DUP_INVOICE_NEAR": 55,
    "DUP_PAYMENT_REF": 85,
    "DUP_PAYMENT_NEAR": 60,
    "AMOUNT_OUTLIER": 60,
    "FREQ_BURST": 45,
    "NEW_PARTY_LARGE": 50,
    "DISCOUNT_UNUSUAL": 45,
    "PRICE_VARIATION": 45,
}

LEVELS = (("high", 75), ("medium", 50), ("low", 25))
# a model-only flag can never be High: it needs support from at least one rule
MODEL_ONLY_CAP = 74
