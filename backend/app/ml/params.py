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
    new_party_percentile: float = 95.0  # of the earlier invoices of the type
    new_party_min_reference: int = 20  # with fewer of them, "large" means nothing
    # parties already trading when the data starts are not "new"
    new_party_grace_days: int = 90
    # DISCOUNT_UNUSUAL: discount % far above the party's usual level
    discount_extra_points: float = 15.0
    discount_min_history: int = 5  # below this, all earlier invoices of the type are the baseline
    # PRICE_VARIATION: unit price against the item's recent median, per invoice type
    price_deviation: float = 0.30
    price_min_history: int = 5
    price_lookback_days: int = 180
    # NEAR_APPROVAL_LIMIT: just below a limit the company configured
    approval_margin: float = 0.05  # within 5% below the limit
    approval_repeat_days: int = 120  # "repeated": several near-limit records in this many days
    approval_repeat_count: int = 2  # from one party, this one included
    approval_creator_count: int = 3  # or entered by one user
    # SUPPLIER_PRICE_HIGH: a supplier's unit price against other suppliers of the same item
    supplier_price_excess: float = 0.25
    supplier_price_window_days: int = 90  # prices of the others within this many days either way
    supplier_price_min_others: int = 2  # other suppliers that sold the item in that window
    supplier_price_min_lines: int = 3  # and at least this many of their lines
    # RELATED_PARTY: shared details; names compared without legal words (Pvt, Ltd, LLP ...)
    related_name_similarity: float = 0.9
    related_min_name_length: int = 6
    # BEHAVIOUR_SHIFT: recent invoices of a party against its own earlier history
    shift_window_days: int = 60  # "recent" for invoice size
    shift_delay_window_days: int = 90  # "recent" for payment delay
    shift_min_recent: int = 3
    shift_min_history: int = 6  # earlier invoices ...
    shift_min_history_days: int = 180  # ... covering at least six months
    shift_size_ratio: float = (
        2.5  # median of recent totals against the earlier median, or its inverse
    )
    shift_size_z: float = 4.0
    shift_delay_days: float = 20.0  # more days late than the party's usual
    shift_delay_z: float = 4.0
    shift_max_flags: int = 4  # a lasting shift is flagged on its first few records only
    # PAYMENT_BURST: payments to or from one party inside any 7-day window
    payment_burst_window_days: int = 7
    payment_burst_min_count: int = 5
    payment_burst_rate_multiple: float = 4.0
    payment_burst_min_history: int = 8
    payment_burst_max_chance: float = 1e-4  # a count this rare for the party's own usual rate
    # PURCHASE_UNUSUAL: an item the supplier never billed, or a quantity far above its usual
    unusual_min_invoices: int = 15  # the supplier's earlier invoices, before "new item" counts
    unusual_min_days: int = 180
    unusual_qty_ratio: float = 5.0
    unusual_qty_z: float = 5.0
    unusual_qty_min_history: int = 6
    # codes switched off, to compare a run with and without them (evaluation only)
    disabled: tuple[str, ...] = ()


@dataclass(frozen=True)
class ModelParams:
    n_estimators: int = 200
    contamination: float = 0.03
    random_state: int = 42
    min_group_size: int = 200
    # 36% of its flags were planted problems, but none that no rule had found: a Low reason
    min_points: int = 25
    max_points: int = 45
    lof_neighbors: int = 20  # Local Outlier Factor: evaluation only, it did not help


@dataclass(frozen=True)
class StatParams:
    """The statistical detector (app/ml/statistical.py). Spreads are on a log scale."""

    threshold: float = 6.0  # robust z
    min_history: int = 5
    min_season: int = 2  # records in the same calendar month of earlier years
    amount_floor: float = 0.15  # smallest spread assumed: ordinary amounts vary by some 15%
    price_floor: float = 0.04

    @staticmethod
    def count_noise(typical: float) -> float:
        """The spread of a count by chance alone: large for small counts."""
        return max(0.1, 1 / max(typical, 1.0) ** 0.5)


@dataclass(frozen=True)
class DetectionParams:
    rules: RuleParams = field(default_factory=RuleParams)
    model: ModelParams = field(default_factory=ModelParams)
    stat: StatParams = field(default_factory=StatParams)
    # learn new model versions from the company's reviews before detecting
    train: bool = False
    user_id: int | None = None  # who asked for it

    def as_dict(self) -> dict:
        return asdict(self)


# What each signal is worth alone, 0 to 100: how often a record carrying it turned out to be a
# planted problem, measured on the development data (seed 42, months 1-30) and pulled towards the
# hand-set value used before by the weight of 20 examples, so a rule seen a few times is not
# trusted blindly: (real + 20 x hand-set) / (seen + 20). See docs/ML_PIPELINE.md, section 4.
# A company's own reviews move these weights further (app/ml/feedback.py).
POINTS = {
    "DUP_INVOICE_EXACT": 94,
    "DUP_INVOICE_NEAR": 80,
    "DUP_PAYMENT_REF": 93,
    "DUP_PAYMENT_NEAR": 80,
    "AMOUNT_OUTLIER": 88,
    "FREQ_BURST": 61,
    "NEW_PARTY_LARGE": 62,
    "DISCOUNT_UNUSUAL": 78,
    "PRICE_VARIATION": 83,
    "NEAR_APPROVAL_LIMIT": 39,  # alone it is common; repeated it is not
    "NEAR_APPROVAL_LIMIT_REPEATED": 64,
    "SUPPLIER_PRICE_HIGH": 90,
    # the data holds too few related parties to measure each kind: all share the 8 found
    "RELATED_PARTY_TAX_ID": 75,
    "RELATED_PARTY_CONTACT": 64,
    "RELATED_PARTY_NAME": 61,
    "RELATED_PARTY_DECLARED": 30,  # not planted, so not measured: the hand-set value
    "BEHAVIOUR_SHIFT": 57,
    "PAYMENT_BURST": 48,
    "PURCHASE_UNUSUAL": 79,
    "STAT_OUTLIER": 94,
}
PRIOR_STRENGTH = 20

# One weight per signal code, the unit reviews are counted in. Where a code has several strengths
# above (or a range, for the model) this is its average, and they all move together.
STANDARD_WEIGHTS = {
    **{code: p for code, p in POINTS.items() if not code.startswith(("RELATED_", "NEAR_"))},
    "NEAR_APPROVAL_LIMIT": 57,
    "RELATED_PARTY": 68,
    "ML_ANOMALY": 35,
}

# Changes whenever a detector, its parameters or the standard weights change; stored with every
# model version.
CODE_VERSION = "2026-12-19"

LEVELS = (("high", 75), ("medium", 50), ("low", 25))
# a model-only flag can never be High: it needs support from at least one rule
MODEL_ONLY_CAP = 74
