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

### 2.1 Phase 8 patterns

Six more rules in `backend/app/ml/patterns.py`. Each one carries its evidence, and its parameters are in `RuleParams` (stored with every run). A pattern can be switched off for a comparison with `RuleParams.disabled`.

| Code | Condition | Points |
|---|---|---|
| `NEAR_APPROVAL_LIMIT` | An invoice total or payment amount from 0 to 5% below the company's approval limit for its kind (`/settings/approval-limits`); without a limit the rule is off. Stronger when 2 or more records from the same party sit just below it within 120 days, or 3 or more were entered by the same user | 30, or 55 when repeated |
| `SUPPLIER_PRICE_HIGH` | A purchase line more than 25% above the median that other suppliers charged for the same item within 90 days (at least 2 other suppliers and 3 lines). `PRICE_VARIATION` compares a supplier with itself, so a supplier that always charges more is only caught here | 50 |
| `RELATED_PARTY` | Two parties (customer and supplier, or two suppliers) share a tax id (65 points), an e-mail or phone (50), or a name that is at least 90% alike once words such as "Pvt Ltd" are dropped (45). Flagged on each party's first invoice, or first payment if it has no invoice, so the finding stays on one record. A party the company **declared** related also flags its invoices above the median total of their type (30) | 30 to 65 |
| `BEHAVIOUR_SHIFT` | A party's last 60 days against its own earlier history (at least 6 earlier invoices over at least 6 months, and 3 recent ones): the median invoice size is at least 2.5 times as large (increases only, with a robust z of at least 4), or the median payment delay of settled invoices is at least 20 days longer (90-day window). Only the first 4 records of a lasting change are flagged | 45 |
| `PAYMENT_BURST` | At least 5 payments to or from one party in 7 days, 4 times its usual count, and a count that a party with that usual rate would reach by chance less than once in 10,000 windows (a Poisson tail, so a busy party needs more than a quiet one) | 45 |
| `PURCHASE_UNUSUAL` | A supplier with at least 15 invoices over at least 180 days bills an item it never billed before; or a quantity at least 5 times its median for that item (z of at least 5, 6 earlier lines) | 45 |

Payments need a `created_by` for the "same user" part of `NEAR_APPROVAL_LIMIT`; imported rows have none, so for them only the same-party repeat counts.

Honest limits of the Phase 8 rules:
- `RELATED_PARTY` sees only what is stored: names and contact details. It cannot see ownership, directors or bank accounts. A shared phone or e-mail can be innocent (a shared accountant); the evidence names what is shared so a reviewer can judge.
- `BEHAVIOUR_SHIFT` needs six months of history and a party with few enough invoices that its 60-day window is not dominated by ordinary ones. A very busy party's shift shows up as an amount outlier at best.
- `NEAR_APPROVAL_LIMIT` fires on honest invoices that happen to land under the limit. Alone it is Low; the reviewer decides.
- `PAYMENT_BURST` flags the payments of a catch-up run (several invoices settled together) as readily as a fraud pattern.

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

A script generates about 40 customers, 25 suppliers, 18 months of history, 3,000 invoices and 2,500 payments, plus bank transactions. It injects duplicates, amount outliers, bursts, discounts, price changes and (Phase 8) near-limit amounts, high supplier prices, related parties, behaviour shifts, payment bursts and unusual purchases into about 5% of records and writes the answer key to a separate file that the pipeline never reads.

Reported measures: recall per anomaly type, precision of the top 50, and share of High flags that are injected cases.

These results show the pipeline works on known patterns. They do **not** measure real-world fraud accuracy.

Run `python -m scripts.evaluate_detection` from `backend/` after importing a generated dataset and running detection. Results with the default settings (December 2026, seed 42):

| Measure | Result |
|---|---|
| Planted records caught | 165 of 166 (99%); every duplicate caught |
| Precision of the top 50 alerts | 92% |
| High alerts that are planted | 94% (48 High alerts) |
| Alerts in total | 307, of which 183 carry a model signal (the model flags its top 3% by design) |

### Phase 8: before and after

`python -m scripts.compare_rules --company CODE --answer-key PATH` runs detection twice on a loaded dataset, first with the six Phase 8 rules switched off, then with the defaults, and scores both. The generator now also plants each Phase 8 pattern (about 5% of records are labelled), so "before" is expected to miss them. Seed 42 is the development seed and seed 7 the validation seed; seed 1234 has not been looked at.

| Dataset | Planted recall before | after | Top-50 precision before | after | High alerts planted before | after |
|---|---|---|---|---|---|---|
| Seed 42, large company (322 labelled) | 80% (218 of 272; behaviour shifts count per party) | 100% | 98% | 100% | 98% of 51 | 97% of 68 |
| Seed 7, large company | 81% (226 of 280) | 100% | 100% | 100% | 100% of 47 | 99% of 68 |
| Seed 42, medium company (RIVER, 12 months) | 80% (83 of 104) | 99% (103 of 104) | 84% | 86% | 100% of 19 | 96% of 25 |

Each new pattern, caught by **its own rule** (behaviour shifts counted per party): seed 42 near-limit 12/12, price 42/42, related 7/7, shift 5/5, burst 26/26, unusual purchase 16/16; seed 7 12/12, 50/50, 7/7, 6/6, 26/26, 16/16; the medium company 6/6, 21/21, 3/3, 3/3, 9/9, 3/3.

Signals on records that were not planted (seed 42): `PAYMENT_BURST` 15 (10 more on payments that settle a planted invoice, which is a consequence), `NEAR_APPROVAL_LIMIT` 6, `BEHAVIOUR_SHIFT` 3. These are the false-alarm cost of the new rules: about 24 extra Low or Medium alerts in 473.

The planted patterns were written by the same person as the rules, so 100% shows the rules do what they say, not that real fraud looks like this. Thresholds were tuned on seed 42 and then checked on seed 7 without changes. The tiny company (about 200 records) has none of the six planted and raised no Phase 8 signal.

`tests/test_detection.py` repeats this on seeds 42 and 7 (and a medium company) and fails if every duplicate or every Phase 8 pattern is not caught by its own rule, if overall recall drops below 95%, or if either precision drops below 85%.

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
