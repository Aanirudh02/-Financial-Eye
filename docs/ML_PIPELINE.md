# ML and AI Pipeline

## 1. Overview

```mermaid
flowchart LR
    DB[(PostgreSQL)] --> L[Load into Pandas]
    L --> F[Feature engineering]
    L --> R[Rule detectors]
    F --> M[Isolation Forest]
    M --> S[Score combiner]
    R --> S
    S --> A[(alerts + signals)]
    A --> UI[Investigation centre]
    A --> LLM[LLM explanation]
```

A run fits the model on current data and scores it. With a few thousand rows this needs no saved model file and no training service. It runs as a background task because the free server has little CPU.

## 2. Rule detectors

Thresholds are configuration values (`backend/app/ml/params.py`) and are stored with each run. For a duplicate pair, the later record is flagged and the earlier one is named in the evidence.

| Code | Condition | Points |
|---|---|---|
| `DUP_INVOICE_EXACT` | Same type, party, normalised number and total | 85 |
| `DUP_INVOICE_NEAR` | Same party and total, dates within 7 days, different number | 55 |
| `DUP_PAYMENT_REF` | Same external reference and amount | 85 |
| `DUP_PAYMENT_NEAR` | Same party, direction and amount within 3 days | 60 |
| `AMOUNT_OUTLIER` | Invoice total with a robust z-score above 3.5 and at least 3 times the median of the party's earlier invoices of the same type (needs 8 or more) | 60 |
| `FREQ_BURST` | At least 6 invoices from one party within 7 days, and 4 times its usual 7-day count (needs 8 earlier invoices) | 45 |
| `NEW_PARTY_LARGE` | Fewer than 3 earlier invoices and a total above the 95th percentile of its type; parties already trading in the first 90 days of data are not new | 50 |
| `DISCOUNT_UNUSUAL` | Discount at least 15 points above the party's median (fewer than 5 earlier invoices: the median of all earlier invoices of the type) | 45 |
| `PRICE_VARIATION` | Unit price more than 30% from the item's median over the previous 180 days, per invoice type (needs 5 or more) | 45 |

Robust z-score: `0.6745 × (x − median) / MAD`. It is not distorted by the outliers it is looking for. When MAD is zero, only the ratio to the median is used.

Near-duplicate rules can hit legitimate recurring bills such as rent, and seasonal bills such as electricity can trip `PRICE_VARIATION`. The reviewer dismisses these, and the dismissal survives later runs.

## 3. Isolation Forest

**Idea:** random splits isolate unusual points in fewer steps than normal points.

**Groups:** separate models for sales invoices, purchase invoices, payments received and payments made. A group with fewer than 200 records is skipped and uses rules only.

**Features**

| Feature | Meaning |
|---|---|
| `log_amount` | Log of total |
| `amount_to_party_median` | Ratio to the party's earlier median |
| `days_since_prev` | Gap since the party's previous record |
| `party_count_7d`, `party_count_30d` | Recent frequency |
| `discount_pct` | Invoices only |
| `max_price_deviation` | Invoices only |
| `credit_days` | Invoices only |
| `is_weekend`, `is_round_amount` | Simple behaviour hints |

Party features use only records dated before the one being scored.

**Settings:** `IsolationForest(n_estimators=200, max_samples="auto", contamination=0.03, random_state=42)`. Trees do not need feature scaling. Missing history values are filled with neutral defaults.

## 4. Score combination

1. Take the raw anomaly score (`-score_samples`) and convert it to a percentile within its group.
2. Only the top 3% get an `ML_ANOMALY` signal, worth 40 to 70 points according to percentile.
3. `risk_score = min(100, strongest signal + 10 × number of other signals)`.

| Level | Score |
|---|---|
| High | 75–100 |
| Medium | 50–74 |
| Low | 25–49 |

A model-only flag can never be High. It needs support from at least one rule.

The score is a **review priority**, not a probability of fraud.

## 5. Explaining model flags

Isolation Forest does not give reasons directly. The evidence lists the three features furthest from the group median, labelled "unusual characteristics". This is a description of the record, not a precise account of the model's decision. SHAP is a later enhancement.

## 6. Synthetic data and evaluation

A script generates about 40 customers, 25 suppliers, 18 months of history, 3,000 invoices and 2,500 payments, plus bank transactions. It injects duplicates, amount outliers, bursts, discounts and price changes into about 3% of records and writes the answer key to a separate file that the pipeline never reads.

Reported measures: recall per anomaly type, precision of the top 50, and share of High flags that are injected cases.

These results show the pipeline works on known patterns. They do **not** measure real-world fraud accuracy.

Run `python -m scripts.evaluate_detection` from `backend/` after importing a generated dataset and running detection. Results with the default settings (December 2026, seed 42):

| Measure | Result |
|---|---|
| Planted records caught | 165 of 166 (99%); every duplicate caught |
| Precision of the top 50 alerts | 92% |
| High alerts that are planted | 94% (48 High alerts) |
| Alerts in total | 307, of which 183 carry a model signal (the model flags its top 3% by design) |

`tests/test_detection.py` repeats this on seeds 42 and 7 and fails if every duplicate is not caught, if overall recall drops below 95%, or if either precision drops below 85%.

## 7. AI financial investigator

```mermaid
sequenceDiagram
    participant U as User
    participant A as API
    participant L as LLM
    participant D as Database
    U->>A: Question
    A->>L: Question + tool definitions
    L->>A: Tool call with arguments
    A->>D: Validated read-only query
    D->>A: Rows with reference codes
    A->>L: Tool result
    L->>A: Answer
    A->>A: Check every cited reference was returned
    A->>U: Answer + links
```

**Tools:** `get_financial_summary`, `search_invoices`, `search_payments`, `get_party_summary`, `list_alerts`, `get_alert`.

**Guardrails**

- No text-to-SQL; each tool is a fixed, parameterised query.
- At most 20 rows per tool result and 4 tool rounds per question.
- Numbers come from tools; the prompt forbids estimating them.
- Unknown reference codes are removed and the answer is marked unverified.
- Imported text is data, never instructions.
- "Explain this flag" sends only that alert's evidence, and the result is cached.
- If the LLM fails or is rate limited, a template built from the signals is returned.

Citation checking confirms that references exist. It cannot prove every sentence is correct, so the UI shows the source records beside the answer.

## 8. Later: XGBoost

After reviewers have marked a few hundred alerts as confirmed or dismissed, a supervised model can rank alerts. Training it earlier on synthetic labels would only relearn the injection script.
