# ML and AI Pipeline

## 1. Overview

```mermaid
flowchart LR
    DB[(PostgreSQL)] --> L[Load into Pandas]
    L --> F[Feature engineering]
    L --> R[Rule detectors]
    L --> Z[Statistical detector]
    F --> M[Isolation Forest]
    M --> S[Score: signal weights or learned model]
    Z --> S
    R --> S
    C[(Closed cases)] -->|an admin asks| T[Learn weights and ranking]
    T -->|an admin switches on| S
    S --> A[(alerts + signals)]
    A --> UI[Investigation centre]
    A --> LLM[LLM explanation]
```

A run fits the unsupervised model on current data and scores it. With a few thousand rows this needs no saved model file and no training service. What is learned from reviews is stored as plain numbers in `ml_models` (section 8); nothing is ever unpickled. Each company has its own models and weights, and no data is shared between companies. It runs as a background task because the free server has little CPU.

## 2. Rule detectors

Thresholds are configuration values (`backend/app/ml/params.py`) and are stored with each run. For a duplicate pair, the later record is flagged and the earlier one is named in the evidence.

| Code | Condition | Points |
|---|---|---|
| `DUP_INVOICE_EXACT` | Same type, party, normalised number and total | 94 |
| `DUP_INVOICE_NEAR` | Same party and total, dates within 7 days, different number | 80 |
| `DUP_PAYMENT_REF` | Same external reference and amount | 93 |
| `DUP_PAYMENT_NEAR` | Same party, direction and amount within 3 days | 80 |
| `AMOUNT_OUTLIER` | Invoice total with a robust z-score above 3.5 and at least 3 times the median of the party's earlier invoices of the same type (needs 8 or more) | 88 |
| `FREQ_BURST` | At least 6 invoices from one party within 7 days, and 4 times its usual 7-day count (needs 8 earlier invoices) | 61 |
| `NEW_PARTY_LARGE` | Fewer than 3 earlier invoices and a total above the 95th percentile of the earlier invoices of its type (at least 20 of them); parties already trading in the first 90 days of data are not new | 62 |
| `DISCOUNT_UNUSUAL` | Discount at least 15 points above the party's median (fewer than 5 earlier invoices: the median of all earlier invoices of the type) | 78 |
| `PRICE_VARIATION` | Unit price more than 30% from the item's median over the previous 180 days, per invoice type (needs 5 or more) | 83 |

Robust z-score: `0.6745 × (x − median) / MAD`. It is not distorted by the outliers it is looking for. When MAD is zero, only the ratio to the median is used.

Near-duplicate rules can hit legitimate recurring bills such as rent, and seasonal bills such as electricity can trip `PRICE_VARIATION`. The reviewer dismisses these, and the dismissal survives later runs.

### 2.1 Phase 8 patterns

Six more rules in `backend/app/ml/patterns.py`. Each one carries its evidence, and its parameters are in `RuleParams` (stored with every run). A pattern can be switched off for a comparison with `RuleParams.disabled`.

| Code | Condition | Points |
|---|---|---|
| `NEAR_APPROVAL_LIMIT` | An invoice total or payment amount from 0 to 5% below the company's approval limit for its kind (`/settings/approval-limits`); without a limit the rule is off. Stronger when 2 or more records from the same party sit just below it within 120 days, or 3 or more were entered by the same user | 39, or 64 when repeated |
| `SUPPLIER_PRICE_HIGH` | A purchase line more than 25% above the median that other suppliers charged for the same item within 90 days (at least 2 other suppliers and 3 lines). `PRICE_VARIATION` compares a supplier with itself, so a supplier that always charges more is only caught here | 90 |
| `RELATED_PARTY` | Two parties (customer and supplier, or two suppliers) share a tax id (75 points), an e-mail or phone (64), or a name that is at least 90% alike once words such as "Pvt Ltd" are dropped (61). Flagged on each party's first invoice, or first payment if it has no invoice, so the finding stays on one record. A party the company **declared** related also flags its invoices above the median total of their type (30) | 30 to 75 |
| `BEHAVIOUR_SHIFT` | A party's last 60 days against its own earlier history (at least 6 earlier invoices over at least 6 months, and 3 recent ones): the median invoice size is at least 2.5 times as large (increases only, with a robust z of at least 4), or the median payment delay of settled invoices is at least 20 days longer (90-day window). Only the first 4 records of a lasting change are flagged | 57 |
| `PAYMENT_BURST` | At least 5 payments to or from one party in 7 days, 4 times its usual count, and a count that a party with that usual rate would reach by chance less than once in 10,000 windows (a Poisson tail, so a busy party needs more than a quiet one) | 48 |
| `PURCHASE_UNUSUAL` | A supplier with at least 15 invoices over at least 180 days bills an item it never billed before; or a quantity at least 5 times its median for that item (z of at least 5, 6 earlier lines) | 79 |

Payments need a `created_by` for the "same user" part of `NEAR_APPROVAL_LIMIT`; imported rows have none, so for them only the same-party repeat counts.

Honest limits of the Phase 8 rules:
- `RELATED_PARTY` sees only what is stored: names and contact details. It cannot see ownership, directors or bank accounts. A shared phone or e-mail can be innocent (a shared accountant); the evidence names what is shared so a reviewer can judge.
- `BEHAVIOUR_SHIFT` needs six months of history and a party with few enough invoices that its 60-day window is not dominated by ordinary ones. A very busy party's shift shows up as an amount outlier at best.
- `NEAR_APPROVAL_LIMIT` fires on honest invoices that happen to land under the limit. Alone it is Low; the reviewer decides.
- `PAYMENT_BURST` flags the payments of a catch-up run (several invoices settled together) as readily as a fraud pattern.

### 2.2 Statistical detector

`STAT_OUTLIER` (94 points), in `backend/app/ml/statistical.py`. It compares three figures with their own earlier history: the amount with the party's earlier records of the same kind, each unit price with the item's earlier prices, and each quantity with what the party usually takes. It uses the logarithm and a robust z-score, from 5 earlier records on, and flags at 6 or more. Ordinary variation sets a floor for the spread, so a very regular bill does not make a small change look extreme. Where there are at least 2 earlier records from the same calendar month, the smaller of the two distances counts, so a summer electricity bill is compared with summers. Amounts and quantities are flagged only when they rise.

It needs little history, so it is also what a company too small for Isolation Forest falls back to.

## 3. Isolation Forest

**Idea:** random splits isolate unusual points in fewer steps than normal points.

**Groups:** separate models for sales invoices, purchase invoices, payments received and payments made. A group with fewer than 200 records is skipped and uses the rules and the statistical detector only.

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
2. Only the top 3% get an `ML_ANOMALY` signal, worth 25 to 45 points according to percentile.
3. Each signal's points are its **weight**: how often a record with that signal alone was a real problem. Signals are combined as independent reasons (a "noisy OR"): `risk_score = 100 × (1 − (1 − p₁/100) × (1 − p₂/100) × …)`. So 60 and 45 make 78.
4. If the company uses a model learned from its closed cases (section 8), that model sets the score instead. A flagged record keeps at least 25, so the model changes the order and hides nothing.

The standard weights were measured on the development data (seed 42, months 1–30) and pulled towards the earlier hand-set values: `(real + 20 × hand-set) / (seen + 20)`. Until Phase 8 the score was the strongest signal plus 10 for each other one; section 6.1 compares the two.

| Level | Score |
|---|---|
| High | 75–100 |
| Medium | 50–74 |
| Low | 25–49 |

A model-only flag can never be High. It needs support from at least one rule.

The score is a **review priority**, not a probability of fraud.

## 5. Explaining model flags

Isolation Forest does not give reasons directly. The evidence lists the three features furthest from the group median, labelled "unusual characteristics". This is a description of the record, not a precise account of the model's decision.

The model learned from closed cases is linear, so it explains itself exactly: a feature's SHAP value is its coefficient times its distance from the average reviewed case, and the values add up to the score's log-odds. The three largest are stored with the alert (`REVIEW_MODEL`) and shown on the case page as "raised it" or "lowered it".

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

(The two tables above are from the phases named; the points have changed since. Current figures for the same data are at the end of section 6.1.)

### 6.1 Phase 9: evaluation over time

`python -m scripts.evaluate_models` needs no database. It generates **36 months** for one company and replays them month by month: each month's records are judged on the books as they stood a week after the month ended, by an Isolation Forest fitted only on earlier records. Months 1–24 train, 25–30 validate, 31–36 test. Seed 42 was used to develop, seed 7 to choose between methods, and seed 1234 was looked at once, at the end.

**Leaks fixed first.** Two were known: the new-party rule compared with later invoices too, and Isolation Forest was fitted on the records it scored. The replay removes others of the same kind: bursts, near-limit repeats and supplier prices look both ways in time, which is right for an alert today but would be hindsight when judging the past. `tests/test_ml_history.py` changes everything after a month and checks that the month's signals, features and scores stay the same.

**Reviews are simulated**: each month an analyst closes the 20 highest alerts with the answer key as the verdict, and only cases closed by the end of month 24 are learned from.

A step was accepted only if the 90% bootstrap range of its PR-AUC gain on seed 7 was above zero and precision at 50 did not fall. PR-AUC is the area under the precision-recall curve: 1.0 means every planted record ranks above every other one.

| Months 25–30 | Score | PR-AUC (90% range) | Precision at 50 | High alerts a month, and how many planted |
|---|---|---|---|---|
| Seed 42, large | Before (strongest + 10) | 0.823 (0.776–0.864) | 98% | 5.8, 97% |
| | Signal weights | 0.961 (0.940–0.977) | 100% | 15.8, 96% |
| | Weights learned from reviews | 0.968 (0.952–0.981) | 100% | 14.8, 100% |
| | Learned ranking model | 0.969 (0.953–0.984) | 100% | 15.8, 99% |
| Seed 7, large | Before | 0.775 (0.709–0.827) | 79% | 3.5, 90% |
| | Signal weights | 0.959 (0.938–0.978) | 100% | 16.0, 91% |
| | Weights learned from reviews | 0.976 (0.963–0.987) | 100% | 14.5, 99% |
| | Learned ranking model | 0.984 (0.970–0.995) | 100% | 15.0, 100% |
| Seed 7, medium | Before | 0.768 (0.697–0.836) | 77% | 2.7, 94% |
| | Signal weights | 0.959 (0.929–0.982) | 94% | 11.2, 91% |
| | Weights learned from reviews (too few for a model) | 0.982 (0.968–0.994) | 100% | 10.3, 97% |

**Final figures: seed 1234, months 31–36, looked at once after the code was frozen**

| Months 31–36 | Score | PR-AUC (90% range) | Precision at 50 | High alerts a month, and how many planted |
|---|---|---|---|---|
| Seed 1234, large | Before | 0.747 (0.694–0.803) | 74% | 4.5, 100% |
| | Signal weights | 0.908 (0.871–0.940) | 94% | 12.5, 89% |
| | Weights learned from reviews | 0.922 (0.888–0.949) | 98% | 10.8, 91% |
| | Learned ranking model | 0.951 (0.928–0.972) | 100% | 9.8, 98% |
| Seed 1234, medium | Before | 0.876 (0.818–0.939) | 78% | 2.0, 100% |
| | Signal weights | 0.979 (0.959–0.994) | 90% | 7.2, 95% |
| | Weights learned from reviews | 0.986 (0.971–0.996) | 90% | 6.2, 100% |

Every planted record that was visible in its month was flagged (110 of 110 and 47 of 47). On the large company every method scores a little lower than on the validation seeds, and on the medium one a little higher; the order of the methods is the same. The gains over the old score are beyond chance on both companies.

**Which detectors earn their place** (seed 7, large, with the signal weights):

| Detectors | PR-AUC | Alerts a month | Planted among them |
|---|---|---|---|
| Rules only | 0.940 | 20.8 | 84% |
| Rules + Isolation Forest | 0.944 | 30.7 | 57% |
| Rules + Local Outlier Factor | 0.945 | 32.5 | 54% |
| Rules + statistical detector | 0.959 | 21.0 | 84% |
| Rules + Isolation Forest + statistical (used) | 0.959 | 30.8 | 57% |
| All four | 0.941 | 38.3 | 46% |

- The **statistical detector** was added: it improves the order at almost no cost.
- **Local Outlier Factor** was evaluated and is not used: it adds false alarms and nothing else.
- **Isolation Forest** adds about 10 alerts a month and, on this data, no planted record the rules miss. It stays because it is the only part that could notice a pattern nobody wrote a rule for, which planted data cannot show; its weight is low, so those alerts sit at the bottom of the queue.

**The same data as in the tables above** (18 months, whole period, today's code): seed 42 large 272 of 272 planted, top 50 100%, 474 alerts; seed 7 large 280 of 280, 100%, 490 alerts; medium 102 of 103 and 112 of 112; tiny 6 of 7 on both seeds. High now holds about 230 alerts on a large company, 94–95% of them planted, where it held 68 before: the old score left most planted records in Medium and Low.

**What these numbers do not show.** The patterns, the rules and the simulated reviewer share one author and one answer key, so the figures show that the pipeline works, not how well it finds real fraud. Real reviewers also make mistakes and close far fewer cases. Payment delays and related parties that only become visible months later cannot be judged in a record's own month, so the replay leaves them out; they are covered by the 18-month evaluation.

`tests/test_detection.py` repeats the 18-month evaluation on seeds 42 and 7 (and a medium company) and fails if every duplicate or every Phase 8 pattern is not caught by its own rule, if overall recall drops below 95%, or if either precision drops below 85%.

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

## 8. Learning from reviews

Closing a case as resolved or as a false alarm gives a label. An admin presses **Learn from reviews** on the Models tab of the Detection page; a detection run then first learns new versions from the company's closed cases, and offers them. Nothing changes until an admin switches a version on, and any version used before can be switched on again.

| What is learned | Needs | How |
|---|---|---|
| Signal weights | 20 closed cases with the signal | `(credit + 20 × standard) / (closed + 20)`, between 25 and 97. The credit of a real case is shared between its signals by their weight, because a reviewer judges the record, not one reason |
| Ranking model | 300 cases to learn from (375 closed in all), at least 40 real and 20 false alarms | Logistic regression over the signals and the record's features |

**Checks against fooling ourselves**
- The oldest 80% of the cases, by closing time, are learned from; the newest 20% only compare the new version with the one in use. A duplicate pair is never on both sides. A version that finds fewer real problems at the top of the queue cannot be switched on.
- Each case's features are rebuilt as they were a week after the record's month (section 6.1), not with today's knowledge.
- Confirmed duplicates that were cancelled afterwards still count as cases.

**Versions** are rows in `ml_models` (`candidate`, `active`, `retired`), never changed or deleted; a run records the versions it used. The unsupervised detectors get a new version when their settings change and need no click. A model trained on other features than today's code computes is not used; the weights decide until it is trained again.

**Why not XGBoost.** The plan was to use it only if it beat scikit-learn's gradient boosting. On seed 7 it did not (PR-AUC 0.984 against 0.987), and neither beat logistic regression (0.993), which is simpler and explains itself. (Measured during development; the final code gives 0.985 for gradient boosting and 0.992 for logistic regression.) So there is no new dependency. `evaluate_models --learners` repeats the comparison, with XGBoost if it is installed.

**Limits.** Reviewed alerts are mostly high-scoring ones, so the labels say little about records nobody looked at; the rules and detectors therefore still decide what is flagged. A reviewer's habits are learned along with their knowledge.
