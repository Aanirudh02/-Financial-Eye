# API Plan

Base path `/api/v1`. JSON in and out. All endpoints except `/auth/login`, `/health` and `/health/db` need a bearer token. FastAPI publishes interactive documentation at `/docs`.

## Conventions

- Lists accept `page`, `page_size` (max 100), `sort`, `date_from`, `date_to`, and return `{ "items": [], "total": 0, "page": 1, "page_size": 25 }`.
- Errors return `{ "detail": "..." }` with 400, 401, 403, 404, 409, 422 or 429.
- Money is returned as a string (`"12500.00"`) to avoid rounding.
- Role needed: R = any user, W = analyst or admin.
- Company routes need the `X-Company-Id` header (missing: 400; not a member or unknown: 404).
- Per-user limits, answered with 429 and `Retry-After` (counted in the server process): report export 20 a minute, import upload 10, attachment upload 20, detection runs 5 (a plain run and a training run share the count), forecast runs 5, bank auto-match 10, AI requests 10. A request refused for its role is 403 and is not counted.

## Endpoints

### System and auth
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/health` | public | Liveness, used to wake the server; does not touch the database |
| GET | `/health/db` | public | Database connectivity |
| POST | `/auth/login` | public | Returns an access token |
| GET | `/auth/me` | R | Current user |

### Imports
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/imports/templates/{entity}` | R | Download a template |
| POST | `/imports/{entity}` | W | Upload file; `entity` = `parties`, `invoices`, `payments`, `bank-transactions` |
| GET | `/imports` | R | History |
| GET | `/imports/{id}` | R | Result and row errors |

### Parties
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET, POST | `/parties` | R / W | List (`type`, `q`), create |
| GET, PATCH | `/parties/{id}` | R / W | Detail, update |
| DELETE | `/parties/{id}` | W | Only without invoices (cancelled ones count) and payments, else 409; audited as `party.deleted` |
| GET | `/parties/{id}/summary` | R | Totals, outstanding, history, flags |
| GET | `/parties/{id}/profile` | R | Invoice size (average, median, largest), days late and share paid late, late invoices by due month (12 months), supplier prices per item against other suppliers, flags by level, signal and outcome |

`PATCH /parties/{id}` also takes `is_related_party` and `related_note` (the declaration used by `RELATED_PARTY`; audited as `party.related_changed`). Declared related parties are set here or in the form, not by import.

### Settings
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/settings/approval-limits` | R | Limits for `sales`, `purchase`, `in`, `out` (null: none) |
| PUT | `/settings/approval-limits` | admin | Replace the limits (amounts above zero); audited as `settings.approval_limits_changed` |
| GET | `/settings/opening-balance` | R | Opening cash balance (`amount`, `as_of`), or null when none is entered |
| PUT | `/settings/opening-balance` | admin | Set it (both fields) or remove it (neither); the date cannot be in the future; audited as `settings.opening_balance_changed` |

### Forecast
| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/forecast/runs` | writer | Make and store a forecast from the books today (201); 422 when there is too little history; audited as `forecast.run` |
| GET | `/forecast/latest` | R | The latest stored run: history, forecast with ranges, method and backtest per series, cash known/new split, actual so far, `stale` and `opening_changed` flags |
| GET | `/forecast/comparison` | R | For each finished month, the latest run made before it began, set against what happened |
| GET | `/forecast/payment-behaviour` | R | Customers' days late and trend, overdue receivables and payables at the last 12 month ends |
| GET | `/forecast/price-trends` | R | Unit-price trend of the top 10 items by spend |
| GET | `/forecast/consolidated` | member | Sum of the latest run of each of the user's own companies (needs no `X-Company-Id`) |

### Invoices
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/invoices` | R | `type`, `party_id`, `status`, `overdue`, `q` |
| POST | `/invoices` | W | Create with items; returns duplicate warnings |
| GET, PUT | `/invoices/{id}` | R / W | Detail with items and payments, replace |
| POST | `/invoices/{id}/cancel` | W | Cancel |

### Payments and bank
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET, POST | `/payments` | R / W | List, record with allocations |
| GET | `/payments/{id}` | R | Detail |
| GET | `/bank-transactions` | R | `matched=true\|false` |
| POST | `/bank-transactions/auto-match` | W | Run matching |
| PUT, DELETE | `/bank-transactions/{id}/match` | W | Manual match (optional) |

### Dashboard
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/dashboard/summary` | R | Headline figures |
| GET | `/dashboard/monthly` | R | Sales, purchases, received, paid by month |
| GET | `/dashboard/ageing` | R | Receivables and payables buckets |
| GET | `/dashboard/top-parties` | R | By `type` |

### Detection and investigation
| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/detection/runs` | W | Start a run; returns 202, or 409 if one is running |
| GET | `/detection/runs/{id}` | R | Poll status; a finished run lists the model versions it used |
| GET | `/detection/models` | R | Versions with their checks, signal weights, closed cases to learn from |
| POST | `/detection/models/train` | Admin | A detection run that first learns new versions from closed cases; 202, or 409 if a run is working |
| POST | `/detection/models/{id}/activate` | Admin | Use a version from the next run on, or go back to an earlier one; 409 if it did worse |
| POST | `/detection/models/{id}/switch-off` | Admin | Stop using the learned ranking model |
| GET | `/alerts` | R | `level`, `status`, `entity_type`, `party_id` |
| GET | `/alerts/{id}` | R | Record, signals, evidence, related records, notes |
| PATCH | `/alerts/{id}` | W | Change status |
| POST | `/alerts/{id}/notes` | W | Add note |
| POST | `/alerts/{id}/explain` | R | Generate or return cached explanation |

### Assistant
| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/assistant/ask` | R | Question over records |
| GET | `/assistant/summary` | R | Summary of suspicious patterns |

### Reports
Phase 11. Any member of the company may read and export; the page for them is in [PHASE_11_BACKLOG.md](PHASE_11_BACKLOG.md).

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/reports/{name}` | R | `name` = `sales`, `purchases`, `financial-summary`, `suspicious` (flagged transactions). Returns title, filters used, headline figures, tables and notes. The registers and flags are paged (`page`, `page_size`); their figures cover every row. The summary is whole |
| GET | `/reports/{name}/export` | R | The whole report as a file: `format=csv` (default; UTF-8 with a byte-order mark) or `format=xlsx` (an Overview sheet and one sheet per table, with real numbers and dates). At most 20,000 rows, else 422 "narrow the filters". Text cells that would start a spreadsheet formula get a leading apostrophe (and are stored as text in Excel). Audited as `report.exported` with the format; 20 exports a minute per user (429) |

Filters (a report refuses a filter it does not use, with 422): `date_from`, `date_to` (all reports; the invoice date, or the date of the flagged record); `party_id` (registers and flags; another company's party is 404); `status` (registers: `unpaid`, `partial`, `paid`, `cancelled`; flags: case status); `overdue` (registers); `level` and `type` (flags). Registers leave cancelled invoices out unless `status=cancelled` is asked for, and cancelled invoices count in no figure. The summary's flows follow the date range; its balances are as of today.

## Examples

**Assistant**

```json
POST /api/v1/assistant/ask
{ "question": "Which supplier payments look duplicated this quarter?" }
```

```json
{
  "answer": "Two outgoing payments to the same supplier have the same amount and are one day apart.",
  "references": [
    { "ref_code": "PM-000412", "entity_type": "payment", "id": 412 },
    { "ref_code": "PM-000415", "entity_type": "payment", "id": 415 }
  ],
  "source": "llm"
}
```

`source` is `template` when no LLM answer is available.

**Alert detail (shortened)**

```json
{
  "id": 17,
  "risk_score": 70,
  "risk_level": "medium",
  "status": "open",
  "record": { "ref_code": "PI-000231", "total": "184500.00" },
  "signals": [
    {
      "code": "AMOUNT_OUTLIER",
      "source": "rule",
      "points": 60,
      "message": "Total is 4.8 times this supplier's median",
      "evidence": { "median": "38400.00", "history_count": 22 }
    },
    {
      "code": "ML_ANOMALY",
      "source": "ml",
      "points": 52,
      "message": "Unusual characteristics: amount ratio, 7-day count, credit days",
      "evidence": { "percentile": 98.2 }
    }
  ]
}
```
