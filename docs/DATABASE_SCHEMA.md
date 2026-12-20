# Database Schema

> Describes the MVP as built. Planned changes for multi-company, investigation, AI, ML and forecasting are in [ENHANCEMENT_PLAN.md](ENHANCEMENT_PLAN.md) (sections 3 and 4).

PostgreSQL. All tables have `id BIGINT` identity primary keys and `created_at TIMESTAMPTZ`. Money is `NUMERIC(14,2)`, never floating point.

## ER diagram

```mermaid
erDiagram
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
    USERS ||--o{ ALERT_NOTES : writes
    USERS ||--o{ IMPORT_BATCHES : uploads
```

## Tables

### users
| Column | Type | Notes |
|---|---|---|
| email | text | unique |
| password_hash | text | Argon2 |
| role | text | `admin`, `analyst`, `viewer` |
| is_active | boolean | |

### parties
| Column | Type | Notes |
|---|---|---|
| party_type | text | `customer`, `supplier` |
| code | text | unique |
| name | text | |
| name_normalized | text | indexed |
| tax_id, email, phone | text | optional |

### invoices
| Column | Type | Notes |
|---|---|---|
| ref_code | text | unique internal reference, `SI-000123` / `PI-000123` |
| invoice_type | text | `sales`, `purchase` |
| party_id | FK parties | |
| invoice_number | text | as printed; **not unique** |
| invoice_number_normalized | text | indexed |
| invoice_date, due_date | date | `due_date >= invoice_date` |
| subtotal, discount_amount, tax_amount, total | numeric | `total = subtotal - discount_amount + tax_amount`, `total >= 0` |
| amount_paid | numeric | maintained from allocations |
| status | text | `unpaid`, `partial`, `paid`, `cancelled` |
| import_batch_id | FK, nullable | |

Overdue is derived: `due_date < today AND amount_paid < total AND status <> 'cancelled'`. It is not stored.

Indexes: `(invoice_type, invoice_date)`, `(party_id, invoice_date)`, `(party_id, total)`.

### invoice_items
| Column | Type | Notes |
|---|---|---|
| invoice_id | FK invoices | cascade delete |
| description | text | |
| item_key | text | normalised description, used to compare prices |
| quantity | numeric(12,3) | > 0 |
| unit_price | numeric(14,2) | >= 0 |
| discount_pct | numeric(5,2) | 0–100 |
| line_total | numeric(14,2) | |

### payments
| Column | Type | Notes |
|---|---|---|
| ref_code | text | unique, `PM-000123` |
| direction | text | `in`, `out` |
| party_id | FK parties | |
| payment_date | date | |
| amount | numeric | > 0 |
| method | text | `bank`, `upi`, `cash`, `cheque`, `card` |
| external_reference | text | UTR, cheque number, indexed |
| import_batch_id | FK, nullable | |

### payment_allocations
`payment_id`, `invoice_id`, `amount`. Unique on `(payment_id, invoice_id)`. The service checks that allocations do not exceed the payment or the invoice balance, and that direction matches invoice type.

### bank_transactions
| Column | Type | Notes |
|---|---|---|
| ref_code | text | unique, `BT-000123` |
| txn_date | date | |
| description, external_reference | text | |
| amount | numeric | > 0 |
| direction | text | `in`, `out` |
| matched_payment_id | FK payments, unique, nullable | |
| import_batch_id | FK, nullable | |

### import_batches
`file_name`, `file_sha256` (unique among successful batches), `entity_type`, `status`, `rows_total`, `rows_imported`, `rows_failed`, `errors JSONB`, `uploaded_by`.

### detection_runs
`status` (`running`, `done`, `failed`), `started_at`, `finished_at`, `params JSONB` (model settings, rule thresholds, feature list), `records_scored`, `alerts_raised`, `error`, `model_versions JSONB` (the versions used, by kind; migration `0007`).

### ml_models
Migration `0007`. Every version of a company's detection parts; rows are never rewritten or deleted.

| Column | Type | Notes |
|---|---|---|
| company_id | FK companies | row-level security, like every company table |
| kind | text | `isolation_forest`, `statistical`, `aggregator` (signal weights), `supervised` (learned ranking) |
| version | int | unique per company and kind |
| status | text | `candidate`, `active`, `retired`; a partial unique index allows one active version per company and kind |
| trained_at, train_from, train_to | timestamptz | closing times of the first and last case learned from; null for parts that learn nothing |
| features, params, metrics | JSONB | a model is plain numbers in `params`; `metrics` compares it with the version then in use on newer cases |
| code_version | text | changes with the detectors' code |
| created_by, activated_at, activated_by | | null user: automatic |

The app's login may read, insert, and update only `status`, `activated_at` and `activated_by`.

### alerts
One row per flagged record.

| Column | Type | Notes |
|---|---|---|
| entity_type | text | `invoice`, `payment` |
| entity_id | bigint | unique with `entity_type` |
| risk_score | int | 0–100 |
| risk_level | text | `high`, `medium`, `low` |
| status | text | `open`, `in_review`, `confirmed`, `dismissed` |
| last_run_id | FK detection_runs | |
| is_active | boolean | false when a later run no longer flags it |
| explanation | text, nullable | cached LLM or template text |

A new run updates score and signals but never overwrites `status` or notes. The cached explanation is cleared when signals change.

### alert_signals
`alert_id`, `code` (for example `DUP_INVOICE`), `source` (`rule`, `ml`), `points`, `message`, `evidence JSONB` (values, baseline, related reference codes).

### alert_notes
`alert_id`, `user_id`, `note`.

### forecast_runs
`id`, `company_id`, `as_of`, `horizon_months` (1 to 24), `history_months`, `method_by_series JSONB`, `backtest JSONB`, `details JSONB` (cash split, notes, opening balance used), `created_by`, `created_at`. Unique (`company_id`, `id`). Append-only: the app login may insert and read, not update or delete; row-level security.

### forecast_points
`company_id`, `run_id`, `series` (`sales`, `purchases`, `cash_in`, `cash_out`, `cash_balance`), `month` (always the 1st), `predicted`, `low`, `high` (`low <= predicted <= high`). Composite foreign key (`company_id`, `run_id`) to `forecast_runs`, unique per (run, series, month). Append-only, row-level security.

The opening cash balance is kept with the company's other settings (`company_settings.opening_cash_balance` and `opening_cash_date`, added in Phase 4, so Phase 10 needed no change there).

## Rules

- Schema changes go through Alembic migrations.
- Invoices with payments are cancelled only after allocations are removed; financial rows are not hard-deleted.
- `alerts.entity_id` has no foreign key because it points to two tables; the service layer guarantees integrity.
