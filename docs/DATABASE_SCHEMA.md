# Database Schema

Brought up to date on 21 December 2026 (Phase 11b) from the models in `backend/app/models/` and migrations `0001` to `0008`. If this text and the models differ, the models win. Which decision led to which column is in [CLAUDE.md](../CLAUDE.md); how isolation works is in [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md) section 6.

PostgreSQL 17. All tables have an `id BIGINT` identity primary key and `created_at TIMESTAMPTZ`. Money is `NUMERIC(14,2)`, never floating point, and travels as a string in the API.

**Company ownership.** Every table except `users` and `companies` (and `company_members`, see Rules) has `company_id` and is under forced row-level security. Foreign keys to another company-owned table are **composite** (`company_id`, `x_id`), so a row cannot point at another company's row. Tables below list only their own columns; `company_id` is implied unless said otherwise.

## ER diagram

```mermaid
erDiagram
    COMPANIES ||--o{ COMPANY_MEMBERS : has
    USERS ||--o{ COMPANY_MEMBERS : "belongs to"
    COMPANIES ||--|| COMPANY_SETTINGS : configures
    COMPANIES ||--o{ PARTIES : owns
    PARTIES ||--o{ INVOICES : has
    PARTIES ||--o{ PAYMENTS : has
    INVOICES ||--|{ INVOICE_ITEMS : contains
    INVOICES ||--o{ PAYMENT_ALLOCATIONS : receives
    PAYMENTS ||--o{ PAYMENT_ALLOCATIONS : splits
    PAYMENTS |o--o| BANK_TRANSACTIONS : matches
    IMPORT_BATCHES |o--o{ INVOICES : loads
    IMPORT_BATCHES |o--o{ PAYMENTS : loads
    IMPORT_BATCHES |o--o{ BANK_TRANSACTIONS : loads
    DETECTION_RUNS ||--o{ ALERTS : updates
    ALERTS ||--|{ ALERT_SIGNALS : explains
    ALERTS ||--o{ ALERT_NOTES : has
    ALERTS ||--o{ ALERT_ATTACHMENTS : has
    AI_OUTPUTS |o--o{ ALERTS : "cached explanation"
    COMPANIES ||--o{ ML_MODELS : versions
    COMPANIES ||--o{ FORECAST_RUNS : makes
    FORECAST_RUNS ||--o{ FORECAST_POINTS : holds
    COMPANIES ||--o{ AUDIT_EVENTS : records
    USERS ||--o{ ALERT_NOTES : writes
    USERS ||--o{ IMPORT_BATCHES : uploads
```

## People and companies

### users
Not company-owned. `email` (unique), `password_hash` (Argon2id), `is_active`, `is_superuser` (creates companies and users, manages members; gives **no** access to company data).

### companies
Not company-owned. `code` (unique), `name`, `is_active`.

### company_members
`user_id`, `company_id`, `role` (`admin`, `analyst`, `viewer`); unique on (`user_id`, `company_id`). A user may have a different role in each company. Not under row-level security (accepted exception, see Rules).

### company_settings
One row per company (`company_id` unique): `approval_limits` JSONB (`sales`, `purchase`, `in`, `out`, each an amount; empty means no limits), `opening_cash_balance` and `opening_cash_date` (the forecast's starting balance), `fiscal_year_start_month` (default 4), `detection_overrides` JSONB.

## Books

### parties
| Column | Type | Notes |
|---|---|---|
| party_type | text | `customer`, `supplier`; cannot change after creation |
| code | text | stored upper-case; unique **per company**; cannot change |
| name | text | |
| name_normalized | text | `normalize_name`: Unicode-aware, case-folded, punctuation dropped; indexed |
| tax_id, email, phone | text | optional |
| tax_id_key, email_key, phone_key | text | the same, cleaned for comparison (phone: last 10 digits, none under 7); indexed; kept in step by the party service; used by `RELATED_PARTY` |
| is_related_party, related_note | bool, text | declared by the company through the party form or API, never by import |

### invoices
| Column | Type | Notes |
|---|---|---|
| ref_code | text | generated from the id, `SI-000123` / `PI-000123`; unique |
| invoice_type | text | `sales`, `purchase`; never changes |
| party_id | composite FK parties | |
| invoice_number | text | as printed; **not unique**, so a duplicate can be stored and investigated |
| invoice_number_normalized | text | indexed |
| invoice_date, due_date | date | `due_date >= invoice_date` |
| tax_pct | numeric(5,2) | the rate that was typed (0–100), so editing shows it rather than one rebuilt from rounded tax |
| subtotal, discount_amount, tax_amount, total | numeric | `total = subtotal - discount_amount + tax_amount`, `total >= 0`; totals come from the lines (`compute_amounts`) |
| amount_paid | numeric | `>= 0`, no upper bound; maintained only by `services/ledger.py` from the allocations |
| status | text | `unpaid`, `partial`, `paid`, `cancelled` |
| import_batch_id | composite FK, nullable | |
| created_by | FK users, nullable | null for imported rows |

Overdue is derived: `due_date < today AND status IN (unpaid, partial)`. It is not stored. Indexes: (type, date), (type, status, due date), (party, date), (party, total), (invoice number).

### invoice_items
`invoice_id` (composite FK, cascade), `description`, `item_key` (normalised description; prices are compared per item), `quantity` numeric(12,3) `> 0`, `unit_price` `>= 0`, `discount_pct` 0–100, `line_total`.

### payments
| Column | Type | Notes |
|---|---|---|
| ref_code | text | `PM-000123`; unique |
| direction | text | `in`, `out` |
| party_id | composite FK parties | |
| payment_date | date | |
| amount | numeric | `> 0` |
| method | text | `bank`, `upi`, `cash`, `cheque`, `card` |
| external_reference | text | UTR, cheque number; indexed |
| import_batch_id | composite FK, nullable | |
| created_by | FK users, nullable | null for imported rows |

A payment names at most one invoice when imported. The unallocated part is `amount` minus the sum of its allocations.

### payment_allocations
`payment_id`, `invoice_id` (both composite FKs), `amount > 0`. Unique on (`payment_id`, `invoice_id`). The service allocates at most up to the invoice's balance and checks that direction matches invoice type.

### bank_transactions
`ref_code` (`BT-000123`), `txn_date`, `description`, `external_reference`, `amount > 0`, `direction`, `matched_payment_id` (composite FK payments, unique, nullable), `import_batch_id`.

### import_batches
`file_name`, `file_sha256`, `entity_type` (`parties`, `invoices`, `payments`, `bank-transactions`), `status` (`completed`, `completed_with_errors`, `failed`), `rows_total`, `rows_imported`, `rows_failed`, `errors` JSONB, `uploaded_by`. A partial unique index on (`company_id`, `file_sha256`) where `rows_imported > 0`: a company cannot load the same file twice, but a file that loaded nothing may be retried.

## Detection and investigation

### detection_runs
`status` (`running`, `done`, `failed`), `started_at`, `finished_at` (both from `clock_timestamp()`), `params` JSONB (thresholds, switches, the run's summary), `model_versions` JSONB (the `ml_models` versions used, by kind), `records_scored`, `alerts_raised`, `error`. One run at a time per company (advisory lock); a run still `running` after 30 minutes counts as dead.

### alerts
One row per flagged record; unique on (`company_id`, `entity_type`, `entity_id`).

| Column | Type | Notes |
|---|---|---|
| entity_type, entity_id | text, bigint | `invoice` or `payment`; no foreign key because it points to two tables, so the service guarantees integrity |
| risk_score, risk_level | int, text | 0–100; `high` (75 and above), `medium` (50), `low` (25) |
| status | text | `open`, `in_review`, `resolved`, `false_alarm` |
| outcome | text, nullable | `duplicate_entry`, `pricing_error`, `suspected_fraud`, `other_issue`; present exactly when `resolved` |
| assigned_to, assigned_at | FK users, timestamptz | only admins and analysts can be assignees |
| closed_at, closed_by | | set exactly when resolved or false alarm |
| last_run_id | composite FK detection_runs | |
| is_active | boolean | false when a later run no longer flags the record |
| explanation_id | composite FK ai_outputs, nullable | the cached validated AI explanation; cleared when signals, status or outcome change |

A new run updates score and signals but never changes status, notes or assignment. A false-alarm reason is stored as a note.

### alert_signals
`alert_id` (cascade), `code` (for example `DUP_INVOICE`), `source` (`rule`, `ml`), `points`, `message`, `evidence` JSONB (values, baseline, related reference codes). The learned ranking model's entry has code `REVIEW_MODEL` and 0 points.

### alert_notes
`alert_id` (cascade), `user_id`, `note`.

### alert_attachments
`alert_id` (cascade), `file_name`, `content_type` (set by the server), `size_bytes > 0`, `sha256`, `data BYTEA` (deferred: not loaded in lists), `uploaded_by`. PDF, PNG, JPEG or CSV, 5 MB each, 100 MB per company; content is checked against the extension.

### ml_models
Every version of a company's detection parts; rows are never rewritten or deleted.

| Column | Type | Notes |
|---|---|---|
| kind | text | `isolation_forest`, `statistical`, `aggregator` (signal weights), `supervised` (learned ranking) |
| version | int | unique per company and kind |
| status | text | `candidate`, `active`, `retired`; a partial unique index allows one active version per company and kind |
| trained_at, train_from, train_to | timestamptz | closing times of the first and last case learned from; null for parts that learn nothing |
| features, params, metrics | JSONB | a model is plain numbers in `params`; `metrics` compares it with the version then in use on newer cases |
| code_version | text | changes with the detectors' code |
| created_by, activated_at, activated_by | | null user: automatic |

The app's login may read, insert, and update only `status`, `activated_at` and `activated_by`.

## Audit, AI and forecasting (append-only)

For these tables the application's database login has `INSERT` and `SELECT` only, and the row-level-security policies cover read and insert only.

### audit_events
`user_id` (null when the system acted), `at` (`clock_timestamp()`), `action`, `entity_type`, `entity_id`, `details` JSONB. Actions: case changes, invoice created, updated (with a field diff) or cancelled, payment created, import finished, detection started, finished or failed, party and settings changes, model switched, forecast run, `report.exported`. Indexed by entity and by time.

### ai_outputs
`kind` (`explanation`, `answer`, `report`), `subject_type`/`subject_id` (an alert for explanations and reports; none for answers), `prompt_version`, `model` (the provider's name, or `template`), `input_hash` (SHA-256 of the evidence pack), `output` JSONB (`summary`, `points` with citations, `caveats`), `validation` JSONB (every attempt's checks), `used_fallback`, `called_model` (counts towards the company's daily cap of 300), `created_by`. Without an LLM key nothing is stored.

### forecast_runs
`as_of`, `horizon_months` (1 to 24), `history_months`, `method_by_series` JSONB, `backtest` JSONB, `details` JSONB (cash split, notes, opening balance used), `created_by`. Unique (`company_id`, `id`).

### forecast_points
`run_id` (composite FK), `series` (`sales`, `purchases`, `cash_in`, `cash_out`, `cash_balance`), `month` (always the 1st), `predicted`, `low`, `high` (`low <= predicted <= high`). Unique per (run, series, month).

## Rules

- Schema changes go through Alembic migrations (`0001` initial, `0002` invoice tax rate and indexes, `0003` multi-company and row-level security, `0004` investigation, `0005` AI outputs, `0006` profiles and rules, `0007` learned models, `0008` forecasts). Alembic runs as the table owner (`MIGRATION_DATABASE_URL`); the API logs in as `financial_eye_app`, which owns nothing.
- **Row-level security** is forced on every company-owned table with a policy on `company_id = ANY(app_company_ids())`, a function that reads the per-request setting `app.company_ids`. `tests/test_security.py` fails if a company table is added without it.
- **Accepted exception:** `company_members`, `users` and `companies` have no row-level security, because they are read to find the user's companies before any company can be chosen. They hold only user, company and role. Putting them under it needs a per-request user setting (see [PHASE_11_BACKLOG.md](PHASE_11_BACKLOG.md)).
- Financial rows are not hard-deleted. Invoices are cancelled, and an invoice with payments allocated cannot be cancelled (there is no way to remove allocations yet). A party can be deleted only if it has no invoice (cancelled ones count) and no payment.
- Cancelled invoices count in no figure or report.
- `invoices.amount_paid` and `status` change only through `app/services/ledger.py`.
- The app login has no `TRUNCATE`, `TRIGGER`, `REFERENCES`, no schema or database `CREATE`, and no `UPDATE` or `DELETE` on the append-only tables (a test checks this).
