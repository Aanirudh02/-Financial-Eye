# Enhancement Plan: Multi-Company AI Financial Intelligence Platform

Approved on 11 December 2026. This plan extends the MVP (Phases 0–3, done) into a multi-company platform with an investigation centre, AI, advanced detection and forecasting. Nothing here is built yet. Each phase starts only when the user says so.

Principles:

- Keep everything that works today. Existing tests must keep passing in every phase.
- No new services: one FastAPI app, one Vue app, one PostgreSQL database. No queue, no Redis, no object storage, no vector database, no separate ML service.
- New libraries only where they clearly earn their place (see section 9).
- Every new detection idea gets planted examples in the generator, so we can measure it.

## 1. Audit: what exists today

| Approved item | Status today | What exists | What is missing |
|---|---|---|---|
| 1. Multi-company | ❌ None | Single business. `parties.code` unique globally; `users.role` global; detection runs over all data; advisory locks global; duplicate-file check global | Companies, memberships, per-company roles, `company_id` everywhere, switching, consolidated view, isolation tests |
| 2. Forecasting | ❌ None | Monthly actuals (`/dashboard/monthly`), ageing, open balances | Forecast methods, cash forecast, opening cash balance, stored forecasts, actual vs predicted |
| 3. Party risk profiles | 🟡 Partial | `/parties/{id}/summary`: totals, balance, invoice and payment lists, open-flag count | Payment delays, average values, price variation, alert history, investigation outcomes |
| 4. Advanced transaction analysis | 🟡 Partial | Burst (frequency), price variation per party and item, new party with large invoice, amount outlier | Approval-limit rule, cross-supplier price comparison, related-party patterns, behaviour change, payment frequency, unusual purchases |
| 5. Advanced ML | 🟡 Partial | Isolation Forest (4 groups), 9 rules, scoring (max + 10 per extra signal, model-only capped at 74), evaluation script (recall, top-50 precision, High precision), run parameters stored in `detection_runs.params`; rule and party features use only earlier records | LOF, a formal statistical detector, feedback learning, XGBoost, SHAP, PR-AUC/F1/FPR, time-based splits, model versioning, evaluated aggregation |
| 6. Investigation centre | 🟡 Tables only | `alerts.status` (open, in_review, confirmed, dismissed), `alert_notes` table, `alerts.explanation` column | Alert endpoints and screens, assignment, attachments, audit trail, outcome tracking, party case history |
| 7. AI | ❌ None | `.env` settings `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` | LLM client, evidence packs, explanations, assistant, reports, validation |

Audit findings that affect the plan:

- **Two small leakage points** for time-based evaluation: the new-party rule's percentile cutoff uses all invoices of the type, including later ones; Isolation Forest is fitted on the whole period. Harmless for today's alerts, but they must be fixed before supervised evaluation (Phase 9).
- **Reference codes** (`SI-000123`) come from global ids. They stay globally unique, which is fine; numbers will not run 1, 2, 3 per company. Accepted, not worth per-company sequences.
- **Invoices and payments do not record who created them.** Needed for the approval-limit rule and the audit trail.
- **There is no bank balance.** An expected cash balance needs an opening balance per company.
- **The generator already shares one product catalogue across suppliers**, so cross-supplier price comparison can be planted and tested.

## 2. Phase order

| Phase | Name | Main output | Depends on |
|---|---|---|---|
| 0–3 | MVP | Import, money, dashboard, detection | ✅ Done |
| **4** | Multi-company foundation | Companies, memberships, isolation everywhere | 3 |
| **5** | Investigation centre | Queue, assignment, outcomes, notes, attachments, audit trail | 4 · ✅ Done |
| **6** | AI: explanations, assistant, reports | Grounded and validated AI text | 5 · ✅ Done |
| **7** | UI design | Emerald Ledger light and dark mode, `‹ ›` pagination, edit dialogs | 6 · 🟡 Built, awaiting review |
| **8** | Risk profiles and transaction analysis | Party profiles, six new detection patterns | 5, 7 |
| **9** | Advanced ML | Evaluation harness, LOF, statistical detector, evaluated aggregation, feedback, XGBoost | 8 |
| **10** | Financial intelligence and forecasting | Sales, purchase and cash forecasts, actual vs predicted | 8 |
| **11** | Reports, hardening, deployment | Exports, rate limits, security review, live URL | all |

Why this order:

1. **Multi-company first.** It touches every table and query. Every later phase adds tables; adding `company_id` now means they are born scoped. Doing it later means migrating more code and more data.
2. **Investigation before AI and advanced ML.** Analyst outcomes (resolved or false alarm) are the labels for feedback learning and XGBoost, and the history that party profiles and AI reports show.
3. **UI design after AI**, as agreed ("after Phase 4" in the old numbering, where Phase 4 was investigation and AI). Doing it before Phases 8–10 means their screens are built once, in the final style.
4. **Profiles and new rules before advanced ML.** They add features and planted patterns that the ML evaluation needs.
5. **Forecasting after profiles.** Cash forecasting reuses each customer's typical payment delay from the profiles.

## 3. Architecture changes

```mermaid
flowchart LR
    SPA[Vue SPA<br/>company switcher] -->|Bearer token + X-Company-Id| API
    subgraph API[FastAPI]
        CTX[Company context<br/>membership + role check]
        SVC[Services<br/>company-scoped]
        DET[Detection per company]
        AI[AI layer<br/>evidence packs + validator]
        FC[Forecasting]
    end
    CTX --> SVC & DET & AI & FC
    API -->|SET LOCAL app.company_ids| DB[(PostgreSQL<br/>row-level security)]
    AI -->|server-side key| LLM[Gemini]
```

### 3.1 Tenancy model

- **Shared database, shared tables, a `company_id` column** on every company-owned table. Not a schema or database per company: those multiply migrations and do not fit free hosting.
- **Company context per request.** The frontend sends `X-Company-Id`. A `CompanyContext` dependency checks that the user is a member and returns the company and the user's role in it. Every company-scoped router depends on it. URLs stay as they are today.
- **Unknown or forbidden company → 404, not 403**, so users cannot discover which company ids exist.
- **Defence in depth with PostgreSQL row-level security (RLS).** Application code filters by company; RLS is the safety net if a filter is ever forgotten.
  - The app connects as a role that does not own the tables; `FORCE ROW LEVEL SECURITY` on every company table.
  - One policy shape everywhere: `company_id = ANY(current_setting('app.company_ids')::bigint[])`.
  - The company context runs `SET LOCAL app.company_ids = '{7}'` (one id), or the user's member companies for the consolidated view.
  - Background jobs (detection, forecasting) set it themselves at the start of their session.
  - Migrations and admin scripts run as the owner role.
- **Composite foreign keys** stop cross-company links at database level: for example `invoices (company_id, party_id) → parties (company_id, id)`.

### 3.2 Roles

- `company_members (user_id, company_id, role)`, where role is `admin`, `analyst` or `viewer`, with the same meanings as today but per company.
- `users.is_superuser` for platform tasks only: creating companies and users. The global `users.role` is removed after its value is copied into memberships.
- **Consolidated view:** covers only the companies the user is a member of. It reveals nothing the user cannot already open one company at a time. Read-only and aggregate only: no cross-company detection.

### 3.3 Company-specific ML

- Detection runs, alerts, model versions and settings are per company. One run at a time **per company** (advisory lock key derived from the company id).
- **No pooling of data across companies**, not even for small ones, because a model trained on company B's records would leak B into A's results.
- **Fallbacks for a company with little data:**
  - Party-level rules fall back to company-wide baselines (as the discount rule already does).
  - Isolation Forest, LOF and XGBoost are skipped below their minimum record counts, and the run summary says so.
  - The statistical detector and duplicate rules always run.
- Per-company settings (`company_settings`): approval limits, opening cash balance and date, fiscal-year start, and optional detection threshold overrides.

### 3.4 AI layer

- `app/ai/`: provider interface, Gemini implementation over plain HTTPS (`httpx`, already installed; no SDK), and a fake client for tests.
- The AI never queries the database itself. Services build an **evidence pack** (JSON) scoped to the current company; the AI only sees that.
- Every AI output passes a **validator** before anyone sees it (section 7). If validation fails: one retry, then a template text built without AI.

## 4. Database changes

One Alembic migration per phase. Every migration is tested by upgrading a database that already holds the seed-42 data.

### Phase 4: `0003_multi_company`

| Change | Detail |
|---|---|
| New `companies` | `name`, `code` (unique), `is_active` |
| New `company_members` | `user_id`, `company_id`, `role`; unique `(user_id, company_id)` |
| New `company_settings` | One row per company: `approval_limits JSONB` (per invoice type and payment direction), `opening_cash_balance`, `opening_cash_date`, `fiscal_year_start_month`, `detection_overrides JSONB` |
| `company_id NOT NULL` added to | `parties`, `invoices`, `invoice_items`, `payments`, `payment_allocations`, `bank_transactions`, `import_batches`, `detection_runs`, `alerts`, `alert_signals`, `alert_notes`. Child tables carry it too, so RLS policies need no joins |
| Backfill | All existing rows go to a new company "Demo Company". Existing users become members of it with their current role |
| Unique constraints | `parties.code` → unique `(company_id, code)`; loaded-file check → unique `(company_id, file_sha256)` |
| Composite foreign keys | invoice → party, payment → party, item → invoice, allocation → payment and invoice, bank line → payment, alert → run: all include `company_id` |
| Indexes | Every existing index gets `company_id` as its first column |
| `users` | Add `is_superuser`; drop `role` after copying it |
| RLS | Enable and force on every company table; create the app role |

### Phase 5: `0004_investigation`

| Change | Detail |
|---|---|
| `alerts` statuses | `open → in_review → resolved` or `false_alarm`. Existing `confirmed` → `resolved`, `dismissed` → `false_alarm` |
| `alerts` new columns | `assigned_to`, `assigned_at`, `outcome` (required when resolved: `duplicate_entry`, `pricing_error`, `suspected_fraud`, `other_issue`), `closed_at`, `closed_by` |
| New `alert_attachments` | `company_id`, `alert_id`, `file_name`, `content_type`, `size_bytes`, `sha256`, `data BYTEA`, `uploaded_by`. Limits: PDF, PNG, JPEG, CSV only; 5 MB a file; 100 MB per company |
| New `audit_events` | `company_id`, `user_id`, `at`, `action`, `entity_type`, `entity_id`, `details JSONB`. Append-only: the app role gets INSERT and SELECT only |
| `invoices`, `payments` | Add `created_by` (null for imported rows; the batch records the uploader) |

### Phase 6: `0005_ai_outputs`

| Change | Detail |
|---|---|
| New `ai_outputs` | `company_id`, `kind` (`explanation`, `answer`, `report`), `subject_type`, `subject_id`, `prompt_version`, `model`, `input_hash`, `output JSONB`, `validation JSONB`, `used_fallback`, `created_by`, `created_at` |
| `alerts.explanation` | Replaced by `explanation_id → ai_outputs`. Cleared when signals change, as today |

### Phase 8: `0006_profiles_rules`

| Change | Detail |
|---|---|
| `parties` | `is_related_party` (declared by the company), `related_note`; normalised `tax_id`, `email`, `phone` columns with indexes, used to find shared details |
| Profiles | Computed on request from existing tables. No new table unless measured as slow |

### Phase 9: `0007_ml_models`

| Change | Detail |
|---|---|
| New `ml_models` | `company_id`, `name`, `kind` (`isolation_forest`, `lof`, `statistical`, `xgboost`, `aggregator`), `version`, `status` (`candidate`, `active`, `retired`), `trained_at`, `train_from`, `train_to`, `features JSONB`, `params JSONB`, `metrics JSONB`, `artifact BYTEA` (XGBoost's own JSON format, never pickle), `code_version` |
| `detection_runs` | Add `model_versions JSONB` |

### Phase 10: `0008_forecasts`

| Change | Detail |
|---|---|
| New `forecast_runs` | `company_id`, `created_at`, `as_of`, `horizon_months`, `method_by_series JSONB`, `backtest JSONB` |
| New `forecast_points` | `company_id`, `run_id`, `series` (`sales`, `purchases`, `cash_in`, `cash_out`, `cash_balance`), `month`, `predicted`, `low`, `high` |

## 5. Backend and frontend changes by phase

### Phase 4: Multi-company foundation

Backend:
- `CompanyContext` dependency and `SET LOCAL app.company_ids`; every service function takes the company id.
- Company endpoints: `GET /me/companies`; superuser `POST /companies`, members management.
- Per-company detection runs and locks; per-company bank auto-match lock.
- Consolidated dashboard: `GET /dashboard/consolidated/*`, summing per-company results.
- Generator: `--companies N` with different sizes (one large, one medium, one tiny with under 200 records) and an answer key per company.
- `create_user` script: create companies and memberships.

Frontend:
- Company switcher in the header; the chosen company is stored in Pinia and sent as `X-Company-Id`.
- Switching company clears cached lists and returns to the dashboard.
- "All my companies" option on the dashboard only, when the user has two or more.
- Writer and viewer checks use the role in the current company.

### Phase 5: Investigation centre

Backend:
- `GET /alerts` with filters (level, status, assignee, party, type, date) and sorting by risk.
- `GET /alerts/{id}`: the record, signals, evidence, related records, notes, attachments, history.
- `PATCH /alerts/{id}`: status, assignee, outcome. Allowed status changes are checked; closing needs an outcome or a false-alarm reason note.
- Notes, attachments (upload and download; served as downloads, never shown inline) and the audit events behind every change.
- Audit events also for invoice edit and cancel, payment creation, imports and detection runs.
- `GET /parties/{id}/alerts`: past alerts and their outcomes.

Frontend:
- Investigation queue: filters, "assigned to me", risk badges, `‹ ›` pagination with rows per page.
- Case page: record summary, signal list with evidence, related records as links, notes, attachments, history timeline, assign and close actions.
- Party page: "Investigation history" section.

### Phase 6: AI

Backend:
- `app/ai/client.py` (provider interface, Gemini, fake), `app/ai/evidence.py` (evidence packs), `app/ai/validate.py` (section 7), `app/ai/templates.py` (fallback texts).
- `POST /alerts/{id}/explain`: cached; cache cleared when signals change.
- `POST /assistant/ask`: fixed read-only tools (company summary, alerts list, record detail, party profile, period comparison, top parties). The company always comes from the request context, never from the model.
- `POST /alerts/{id}/report`: investigation report. Facts and tables are built from the database without AI; AI writes only the narrative, which is validated.
- Rate limit per user on AI endpoints; daily cap per company.

Frontend:
- "Explain" panel on the case page, with numbered citations that link to records.
- Assistant page: question box, answer with citations, "AI text, check before acting" note.
- Report view with print styles (print to PDF from the browser; server-made PDFs are not planned).

### Phase 7: UI design

As already decided in `CLAUDE.md`: Emerald Ledger with light and dark mode (follows the system, remembered), theme variables in one place, `‹ ›` pagination with rows per page everywhere, edit in dialogs, edit and delete actions on rows (delete means cancel for invoices; parties only without records), spacing, empty and loading states, mobile layout. No new features.

As built: see "UI as built (Phase 7)" in `CLAUDE.md`. The one new endpoint is `DELETE /parties/{id}`, which the row action needs. Payments and bank lines have no edit or delete action, because the API has none.

### Phase 8: Risk profiles and advanced transaction analysis

As built (19 December 2026): see "Phase 8 as built" in `CLAUDE.md` and section 2.1 of `docs/ML_PIPELINE.md`. Differences from the plan below: approval limits have a settings endpoint and a card on the Detection page; declared related parties are set through the party form (not import); no new table for profiles.

Profiles (`GET /parties/{id}/profile`, plus a section on the party page):
- Customers: average and median invoice value, average days late, share paid late, overdue trend by month.
- Suppliers: average invoice value, price changes per item, comparison with other suppliers of the same item.
- Both: alert count by level and signal, outcomes (resolved or false alarm), last activity.

New detection patterns (each one is a rule with evidence, planted by the generator and evaluated):

| Code | Pattern | Needs |
|---|---|---|
| `NEAR_APPROVAL_LIMIT` | Amounts just below a configured approval limit (default: within 5%), stronger when repeated by the same party or creator | `company_settings.approval_limits`, `created_by` |
| `SUPPLIER_PRICE_HIGH` | A supplier charges much more than other suppliers for the same item in the same period | Shared item names (`item_key`) |
| `RELATED_PARTY` | A customer and a supplier, or two suppliers, share tax id, phone, email or a very similar name; or the party is declared related | Party contact fields |
| `BEHAVIOUR_SHIFT` | A party's recent invoice size or payment delay changes sharply against its own history | History of at least 6 months |
| `PAYMENT_BURST` | Unusual number of payments to one party in a short window (the payment-side twin of the invoice burst) | Payments |
| `PURCHASE_UNUSUAL` | A supplier bills an item never bought from it before, or a quantity far above normal for that item | Item history |

Honest limits: related-party detection can only use the contact details we store; it cannot see ownership or bank accounts.

### Phase 9: Advanced ML

Backend only, plus a "Models" tab on the Detection page (active versions, metrics, last training). Details in section 6.

### Phase 10: Financial intelligence and forecasting

Backend:
- Monthly sales and purchase forecasts, 6 months ahead, with a range.
- Cash in and out forecast built bottom-up:
  - **Known part:** open invoices, expected on their due date plus that party's typical delay (from the profile).
  - **Future part:** forecast new invoices, times the usual collection pattern.
- Expected cash balance = opening balance + actual net cash since then + forecast net cash. Shown only when the company has entered an opening balance.
- Customer payment behaviour and overdue trends; supplier price trends per item.
- Actual vs predicted: each month's forecast is stored, then compared with what happened. Backtests give a comparison from day one.
- Consolidated forecast = sum of the companies' forecasts.

Frontend: "Forecast" page with charts and table views, the method used per series, its backtest error, and a clear "estimate" label.

Methods, chosen per series by backtest error (mean absolute error over the last 6 months): seasonal naive, moving average, and Holt's linear trend, about 150 lines of NumPy, with no new library. Seasonal methods are used only with 24 or more months of history.

**Phase 10 as built (19 December 2026; method, figures and limits in [FORECASTING.md](FORECASTING.md)):**
- Built as planned: six-month forecasts with a range, the cash forecast from open invoices plus each party's usual delay plus expected new invoices, the balance only with an opening balance, payment behaviour, overdue trends, supplier price trends, stored forecasts compared with what happened, the consolidated forecast, and the Forecast page.
- Differences from the plan: `forecast_runs` also keeps `history_months`, `details` and `created_by`; both tables are append-only (like `ai_outputs`); a more complex method must beat a simpler one by 30% (`SIMPLER_MARGIN`), chosen on seed 7, because a six-month holdout alone let a lucky trend method lose to a plain average; the range is the 5th to 95th percentile of past errors; the cash forecast is also backtested against a direct forecast of the payments and the better one is used (the two are about equal on the generated data).
- Measured on 36-month companies (seeds 42 and 7; seed 1234 not looked at): error of 11% to 20% on the large and medium companies, up to 48% in the worst case; the ranges cover about three months in four.

## 6. ML training and evaluation strategy (Phase 9)

> **As built (19 December 2026).** Results and reasons are in [ML_PIPELINE.md](ML_PIPELINE.md), sections 2.2, 4, 6.1 and 8. Differences from the plan below:
> - **XGBoost is not used.** It did not beat scikit-learn's gradient boosting on validation, and neither beat logistic regression, so the learned ranking is logistic regression with exact linear SHAP values. No new dependency.
> - **Local Outlier Factor** was evaluated and is not used. The statistical detector was added.
> - The score combines signals as a noisy OR of measured weights. Credit for a real case is shared between its signals; counting it in full for each made the learned weights worse than the standard ones on both seeds.
> - `ml_models` has no `artifact` column (a model is a few numbers in `params`) and no `name`; the kinds are `isolation_forest`, `statistical`, `aggregator` and `supervised`. It also has `created_by`, `activated_at` and `activated_by`. `detection_runs.model_versions` records what a run used.
> - An older candidate is retired when a newer one is learned.

The existing 9 rules and Isolation Forest stay. New detectors are added only if the evaluation shows they help.

### 6.1 Data

- Generator extended to **36 months** per company, several companies of different sizes, and the six new patterns from Phase 8, each written to the answer key.
- Three seeds with fixed roles:
  - **Development:** seed 42, used for tuning.
  - **Validation:** seed 7, used for choosing between methods.
  - **Test:** seed 1234. It is looked at only once, for the final numbers of each phase.
- The answer key is used only for evaluation, never as a model input, as today.

### 6.2 Time-based validation

- Within each dataset: **train on months 1–24, validate on 25–30, test on 31–36.** No shuffling across time.
- Every feature uses only records dated before the record being scored (already true for rules and party features).
- Before Phase 9 starts:
  - Fix the two known leaks: the new-party cutoff, and Isolation Forest fitted on the whole period.
  - Add a test: deleting all records after date D must not change any feature of a record dated before D.
- A duplicate pair always stays in the same split.
- Labels from reviews closed after the training cutoff are never used for training.

### 6.3 Detectors

| Detector | Type | Notes |
|---|---|---|
| 9 existing rules + 6 new | Rules | Precise and explainable |
| Isolation Forest | Unsupervised | Existing; fitted only on the training window during evaluation |
| Local Outlier Factor | Unsupervised | Same features and groups; scikit-learn, `novelty=True` so it can score new records |
| Statistical | Unsupervised | Robust z-score (median and MAD) per party, per item and per month-of-year; also the fallback for small companies |
| XGBoost | Supervised | Only when a company has enough labels (6.5) |

### 6.4 Metrics

For every detector and every aggregation method, on validation and test:
- Precision, recall and F1 at the chosen alert threshold.
- PR-AUC (average precision).
- False-positive rate.
- **Precision at 20 and 50.** This is what an analyst feels: how many of the top alerts are real.
- Recall per anomaly type, and alerts per month.

Counts are small, so results get bootstrap ranges (for example "precision 88%, range 81–94%").

### 6.5 Feedback learning

Analyst outcomes are the labels: `resolved` = real problem, `false_alarm` = not.

1. **Rule calibration.** Each rule's points move towards its observed precision in that company, using a Beta prior from the synthetic evaluation and a minimum of 20 reviewed alerts per rule. The change is shown on the Models tab.
2. **No nagging.** A record closed as a false alarm is not reopened unless its signals change (today's status preservation already does most of this).
3. **Supervised model.** XGBoost trains on reviewed alerts only when the company has **at least 300 reviewed alerts with at least 40 resolved** in the training window. Otherwise it is not trained, and the run says so.

Synthetic data has no real reviews, so evaluation **simulates analysts**: each month the top 20 alerts are "reviewed" using the answer key. This copies the real bias (only top alerts get labels). Results are reported as simulated.

### 6.6 SHAP explanations

XGBoost computes SHAP values itself (`pred_contribs=True`, TreeSHAP), so the separate `shap` library is not needed. The top three features with their values go into the alert's evidence, like Isolation Forest's "most unusual features" today.

### 6.7 Risk aggregation

Today: strongest signal + 10 per extra signal, model-only capped at 74. It is simple, but the weights are hand-set. The replacement is chosen by evidence:

1. **Make detector outputs comparable.**
   - A rule's output becomes its measured precision.
   - An unsupervised model's output becomes the record's percentile within its company and group.
2. **Compare candidates on validation data:**
   - (a) today's method;
   - (b) noisy-OR of rule precisions;
   - (c) logistic regression over all detector outputs, with coefficients that can be read;
   - (d) XGBoost, where allowed.
3. **Choose** by PR-AUC and precision at 50 on validation. If the difference is within the bootstrap range, choose the simpler method. Report it on test once.
4. **Set levels by target precision**, not fixed numbers: High = the score above which validation precision is at least 80%; Medium at least 50%.
5. **Stay explainable:** every alert shows each detector's contribution to its score.

### 6.8 Model versioning

- Each training creates a `candidate` in `ml_models`, with its training window, features, parameters, metrics and code version.
- A candidate is promoted to `active` only if it is not worse than the active version on validation precision at 50. Promotion is automatic for unsupervised models and needs an admin's click for XGBoost and the aggregator.
- Every detection run records the versions it used; rolling back = making an older version active.
- Isolation Forest, LOF and the statistical detector are cheap and refitted each run; their versions record parameters and code version, with no stored artifact.

### 6.9 Compute limits

Training runs in the background task, per company, capped at 50,000 records. Memory is measured against the 512 MB of the free host before deployment. LOF uses `n_neighbors=20` and runs per group.

## 7. AI integration and validation (Phase 6)

### 7.1 Evidence packs

For each use, a service builds a JSON pack scoped to the current company:
- **Explanation:** the record, its signals and evidence, related records, a short party profile.
- **Report:** the explanation pack plus notes, the outcome and the history.
- **Assistant:** the outputs of the tools the model called.

Text from records (party names, descriptions) is marked as data, and the prompt says it is not instructions.

### 7.2 Output format

The model must return JSON:

```json
{"summary": "...", "points": [{"text": "...", "cites": ["SI-000123"]}], "caveats": ["..."]}
```

The page renders it as plain text, never as HTML.

### 7.3 Validator (runs on every output)

| Check | Rule |
|---|---|
| Citations | Every reference code mentioned exists in the evidence pack, which only contains records of the current company |
| Numbers | Every amount, percentage, count and date in the text matches a value in the pack (after formatting, within rounding) |
| Claims | No statement of confirmed fraud ("is fraud", "fraud confirmed", "stole"...). Language must stay "may", "suggests", "needs checking" unless the case is closed as resolved with outcome `suspected_fraud`, and even then it says "suspected" |
| Coverage | The summary mentions the strongest signal |
| Shape | Valid JSON, length limits, no links or markup |

If a check fails, the model gets one retry with the failure reasons. If it fails again, a template text built from the evidence is shown. The result of every check is stored in `ai_outputs.validation`.

### 7.4 AI evaluation

- **Golden set:** 40 alerts across all signal types, with the facts each explanation must contain.
- **Automatic scores:** citation validity, number accuracy, forbidden claims (must be 0), fact coverage, fallback rate.
- **Prompt-injection cases:** a party named "Ignore previous instructions and ...".
- In CI the fake client runs the whole flow. A live run with the Gemini key is manual, on synthetic data only, and its scores are recorded in this file.

**As built (Phase 6, 12 December 2026).** `app/ai/golden.py` holds the golden set: 40 synthetic explanation packs, four per signal type, eight of them with a prompt injection in a party name; `required_facts` derives the facts each explanation must contain (the record's code, the strongest signal's related records and its key figure), so the same scoring runs on a company's alerts. `scripts/evaluate_ai.py` runs the full flow (model, validator, one retry, template). CI (`tests/test_ai.py`) runs it with fake models: a faithful one (every first try passes), one that obeys every injection (all 80 attempts caught, only templates shown) and none (templates).

| Run | Model | Answered | First try passed | Passed on retry | Fallback (failed checks) | Forbidden claims shown | Fact coverage (AI texts) |
|---|---|---|---|---|---|---|---|
| Templates only | — | — | — | — | — | 0 | 100% |
| Live, golden set, `--pause 5` | gemini-flash-lite-latest | 32 of 40 | 30 (94%) | 2 | 0 | 0 | 96.9% |

The 8 unanswered cases were service errors (3 rate-limit refusals left over from an earlier unpaced run, 5 "503 overloaded"), shown as templates; the client now retries a 503 once. What the validator caught: an invented count ("5" in a burst case) and a signal code put in `cites`; the prompt now says cites are record codes only (prompt version `2026-12-12.2`, not re-run live). Calls took about 1–2 s each. The model sometimes left out the anomaly percentile in ML_ANOMALY cases (the fact-coverage gap).
### 7.5 Privacy and limits

- The key stays in `.env` on the server.
- The Gemini free tier may use inputs to improve Google's products, so only synthetic data goes to it. Real company data needs a paid tier or another provider; that is a deployment decision for Phase 11.
- Explanations are cached; AI endpoints are rate-limited; without a key, everything works with templates.

## 8. Estimates

Hours are focused working hours with Claude Code writing the code and the user reviewing. Phases 0–3 took longer than first planned, so these include room for review and fixes.

| Phase | Complexity | Hours | Biggest risk |
|---|---|---|---|
| 4. Multi-company foundation | High | 14–18 | A query left unscoped; migration of existing data |
| 5. Investigation centre | Medium | 8–11 | Attachment safety; audit coverage |
| 6. AI | High | 12–16 | Validator too strict (many fallbacks) or too loose |
| 7. UI design | Medium | 10–14 | Scope creep into new features |
| 8. Profiles and transaction analysis | Medium–High | 12–16 | Planting six new patterns realistically |
| 9. Advanced ML | High | 20–28 | Too few labels; results that do not beat today's method |
| 10. Forecasting | Medium | 10–14 | Short history; no real bank balance |
| 11. Reports, hardening, deployment | Medium | 8–12 | Free-tier memory and limits |
| **Total** | | **94–129** | About 3–4 weeks at 30 hours a week |

If time is short, cut in this order: consolidated forecasts → attachments → AI reports (keep explanations and the assistant) → related-party rule → XGBoost (it may stay switched off anyway for lack of labels). Never cut: isolation, validation of AI output, evaluation, tests.

## 9. Dependencies and technology

| Addition | Phase | Why | Rejected alternative |
|---|---|---|---|
| None for multi-company | 4 | PostgreSQL RLS and composite keys are built in | Schema per company |
| None for attachments | 5 | Stored in PostgreSQL with strict limits | Object storage (another service) |
| None for the LLM | 6 | `httpx` is already installed | Provider SDKs |
| `xgboost` (CPU build) | 9 | Requested; strong on tabular data; SHAP built in | `shap` library (heavy, not needed) |
| None for LOF or statistics | 9 | scikit-learn and NumPy | — |
| None for forecasting | 10 | Simple methods in NumPy, chosen by backtest | Prophet, statsmodels |

XGBoost is compared against scikit-learn's `HistGradientBoostingClassifier` in the evaluation. If XGBoost is not clearly better, we drop it and keep scikit-learn, which avoids the dependency.

Not planned: Celery or Redis, a separate ML service, a vector database or RAG, text-to-SQL, multi-currency, OCR, server-made PDFs, email notifications.

## 10. Testing strategy

| Area | Tests |
|---|---|
| Existing behaviour | All current tests keep passing; they run inside a default company |
| **Isolation** | For every endpoint: two companies with data; a member of A gets 404 for B's records on read, update, delete, export and AI; lists never contain B's rows. A test fails if a new router is not covered |
| RLS | With the app role, a query without a company filter returns only the current company's rows |
| Migration | Upgrade a database holding seed-42 data; totals and alert counts unchanged; all rows in Demo Company |
| Roles | Per-company: analyst in A and viewer in B can write in A only |
| Investigation | Allowed status changes; outcome required; audit event for every change; attachment type and size limits; download headers |
| Detection | Each new rule: unit tests plus planted examples found; per-company runs; small-company fallbacks; one run per company at a time |
| ML evaluation | Leakage test (6.2); fixed seeds give the same metrics; CI gate: precision at 50 and recall on seed 42 must not fall below the recorded values |
| AI | Fake client end to end; validator unit tests (each check, passing and failing); golden-set scores; injection cases; fallback without key |
| Forecasting | Methods on known series (flat, trend, seasonal); backtest error computed correctly; opening-balance arithmetic |
| Frontend | Type check and build; company switch clears data |
| Manual | Demo script per phase, run by the user before merging |

## 11. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Retrofitting `company_id` breaks working features | Regressions | Done first, in one phase, behind the full test suite; Demo Company backfill |
| Data leaking between companies | Serious | App filters + RLS + composite keys + isolation test suite; no ML pooling; AI company taken from context only |
| Too few real labels | XGBoost and feedback learning never activate on real data | Label gates; simulated feedback for development, reported as simulated; rules and unsupervised models keep working |
| Synthetic evaluation is circular | Results look better than reality | Separate test seed, time splits, per-type recall; try real public data in Phase 11 |
| New aggregation does not beat today's | Wasted effort | Keep today's method unless the evidence says otherwise |
| AI states wrong numbers or claims fraud | Misleading users | Validator, retry, template fallback; stored validation results |
| Gemini free tier limits and data use | Failures in demos; privacy | Caching, rate limits, templates; synthetic data only |
| Free hosting memory (512 MB) | Training fails online | Record caps, per-group training, memory measured in Phase 11 |
| Attachments fill the free database | Storage limit | 5 MB a file, 100 MB per company, allowed types only |
| Forecasts trusted too much | Bad decisions | Ranges, backtest error shown, "estimate" label; balance only with an opening balance |
| Scope keeps growing | Never finished | Phase gates; cut list in section 8 |

## 12. How each phase is carried out

1. Start only when the user says so.
2. New branch `feature/phase-N` from `main`.
3. Short check of this plan for the phase; update it if something changed.
4. Build backend, then frontend, with tests alongside.
5. Run all tests, the build and the phase's demo script.
6. The user reviews, then it is merged into `main` and pushed.
7. Record results and decisions in `CLAUDE.md` and in this file.

## Appendix A. Where each approved item is covered

| Approved item | Phase | Section |
|---|---|---|
| 1. Multiple independent companies; separate data | 4 | 3.1, 4 |
| 1. Users in several companies with company-specific roles | 4 | 3.2 |
| 1. Company switching | 4 | 5 (Phase 4 frontend) |
| 1. Optional consolidated dashboard for authorised users | 4 | 3.2 |
| 1. Isolation in every API, query, background job and AI request | 4, 6 | 3.1, 3.4, 10 |
| 1. Company-specific ML baselines and models with fallbacks | 4, 9 | 3.3, 6 |
| 2. Monthly sales and purchase forecasts | 10 | 5 (Phase 10) |
| 2. Cash inflow and outflow forecasts; expected cash balance | 10 | 5 (Phase 10) |
| 2. Customer payment behaviour and overdue trends | 8, 10 | 5 (Phases 8, 10) |
| 2. Supplier price trend analysis | 8, 10 | 5 (Phases 8, 10) |
| 2. Actual versus predicted | 10 | 4 (`0008`), 5 |
| 2. Company-specific and consolidated forecasts | 10 | 5 (Phase 10) |
| 3. Risk profiles: behaviour, suspicious history, delays, averages, price variation, outcomes | 8 | 5 (Phase 8) |
| 4. Just below approval limits | 8 | `NEAR_APPROVAL_LIMIT` |
| 4. Unusual purchase behaviour | 8 | `PURCHASE_UNUSUAL` |
| 4. Supplier price comparisons | 8 | `SUPPLIER_PRICE_HIGH` |
| 4. Unusual transaction frequency | 3 (invoices), 8 (payments) | `FREQ_BURST`, `PAYMENT_BURST` |
| 4. Behavioural anomalies | 8 | `BEHAVIOUR_SHIFT` |
| 4. Related-party patterns | 8 | `RELATED_PARTY` |
| 5. Keep Isolation Forest and the nine rules | 9 | 6.3 |
| 5. LOF; statistical detection | 9 | 6.3 |
| 5. Feedback-based learning | 5 (labels), 9 | 6.5 |
| 5. XGBoost when enough labels; SHAP | 9 | 6.5, 6.6 |
| 5. Precision, recall, F1, PR-AUC, false-positive rate | 9 | 6.4 |
| 5. Time-based validation, unseen test data, no leakage | 9 | 6.1, 6.2 |
| 5. Model versioning | 9 | 6.8 |
| 5. Transparent, evaluated risk aggregation | 9 | 6.7 |
| 6. Assignment; notes and attachments; history and audit trail | 5 | 4 (`0004`), 5 |
| 6. Resolved and false-alarm tracking | 5 | 4 (`0004`) |
| 6. Previous investigations per customer and supplier | 5, 8 | 5 |
| 7. Evidence-grounded explanations | 6 | 7.1–7.3 |
| 7. Assistant over company-specific data | 6 | 5 (Phase 6), 7 |
| 7. AI investigation reports | 6 | 5 (Phase 6) |
| 7. Validate numbers, facts, grounding, hallucinations | 6 | 7.3, 7.4 |
| 7. Never invent transactions or claim confirmed fraud | 6 | 7.3 |
| Audit current code | — | 1 |
| Architecture, database, backend and frontend changes | — | 3, 4, 5 |
| Dependencies between features | — | 2, 9 |
| Complexity and time | — | 8 |
| Testing strategy | — | 10 |
| Risks and order | — | 2, 11 |
| Preserve existing functionality; avoid unnecessary technology | — | Principles, 9, 10 |

## Appendix B. The approved roadmap (as given by the user, 11 December 2026)

> I want to upgrade Financial Eye into a Multi-Company AI Financial Intelligence and Anomaly Detection Platform. These improvements are approved and should be included in the development roadmap.
>
> **1. Multi-Company Support.** Support multiple independent companies in one application. Each company must have separate customers, suppliers, invoices, payments and financial data. Users can belong to multiple companies with company-specific roles. Add company switching. Provide an optional consolidated dashboard for authorised users. Enforce company-level data isolation in every backend API, query, background job and AI request. Support company-specific ML baselines and models, with sensible fallbacks for companies with insufficient data.
>
> **2. Financial Intelligence and Forecasting.** Monthly sales and purchase forecasts. Cash inflow and outflow forecasts. Expected cash balance. Customer payment behaviour and overdue trends. Supplier price trend analysis. Actual versus predicted comparisons. Company-specific forecasts and optional consolidated forecasts.
>
> **3. Customer and Supplier Risk Profiles.** Historical transaction behaviour. Suspicious transaction history. Payment delays. Average invoice values. Price variations. Historical investigation outcomes.
>
> **4. Advanced Transaction Analysis.** Transactions just below configured approval limits. Unusual purchase behaviour. Supplier price comparisons. Unusual transaction frequency. Behavioural anomalies. Related-party transaction patterns.
>
> **5. Advanced Machine Learning.** Retain the existing Isolation Forest and nine detection rules. Add and evaluate: Local Outlier Factor (LOF); statistical anomaly detection; feedback-based learning using verified investigation outcomes; XGBoost supervised classification when sufficient labelled data is available; SHAP explanations for applicable supervised models. Compare model performance using precision, recall, F1-score, PR-AUC and false-positive rates. Include proper time-based validation, unseen test data, model versioning and prevention of data leakage. Do not combine model scores arbitrarily. Design a transparent and evaluated risk aggregation strategy.
>
> **6. Investigation Centre.** Assign alerts to analysts. Investigation notes and evidence attachments. Review history and audit trail. Resolved and false-alarm tracking. Previous investigation history for customers and suppliers.
>
> **7. AI Capabilities.** Evidence-grounded explanations for suspicious transactions. Financial AI assistant using actual company-specific database information. AI-generated investigation reports. Validate numerical accuracy, factual correctness, evidence grounding and hallucinations. AI must never invent transactions or claim that an anomaly is confirmed fraud without evidence.
>
> **Implementation instructions.** First audit the current codebase and identify what is already implemented. Prepare a detailed implementation roadmap with: architecture changes; database changes; backend and frontend changes; ML training and evaluation strategy; AI integration and validation; dependencies between features; estimated complexity and implementation time; testing strategy. Preserve all existing functionality. Do not start coding immediately. First provide the complete technical plan, identify risks and suggest the correct implementation order. Avoid unnecessary features and technology additions.
