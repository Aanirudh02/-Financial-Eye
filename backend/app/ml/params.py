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
    "NEAR_APPROVAL_LIMIT": 30,  # alone it is common; repeated it is not
    "NEAR_APPROVAL_LIMIT_REPEATED": 55,
    "SUPPLIER_PRICE_HIGH": 50,
    "RELATED_PARTY_TAX_ID": 65,
    "RELATED_PARTY_CONTACT": 50,
    "RELATED_PARTY_NAME": 45,
    "RELATED_PARTY_DECLARED": 30,
    "BEHAVIOUR_SHIFT": 45,
    "PAYMENT_BURST": 45,
    "PURCHASE_UNUSUAL": 45,
}

LEVELS = (("high", 75), ("medium", 50), ("low", 25))
# a model-only flag can never be High: it needs support from at least one rule
MODEL_ONLY_CAP = 74
