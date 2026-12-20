# Master Plan

> **Update, 11 December 2026.** The MVP below is built (Phases 0–3). An enhancement to a multi-company AI financial intelligence and anomaly detection platform is approved: see [ENHANCEMENT_PLAN.md](ENHANCEMENT_PLAN.md). These decisions below are changed by it:
>
> | Decision | Was | Now |
> |---|---|---|
> | Tenancy | One organisation | Many companies in one app; `company_id` on every company table, PostgreSQL row-level security, per-company roles |
> | XGBoost | Postponed | Evaluated in Phase 9 and not used: logistic regression on reviewed alerts did at least as well |
> | SHAP | Not planned | Exact SHAP values of the linear model (Phase 9); no `shap` library |
> | Risk score | Strongest signal + 10 per extra | Replaced in Phase 9 by measured signal weights combined as independent reasons |
> | File storage | Uploads parsed and discarded | Same for imports; investigation attachments stored in PostgreSQL with strict limits |
> | Forecasting | Not planned | Phase 10 (built, awaiting review): simple methods chosen by backtest, see FORECASTING.md |
>
> Everything else below still holds.

## 1. Goal

Deliver a working, deployed AI + ML MVP in three focused days (about 35 hours). The demo story is:

> Import data → see the financial position → see what looks wrong → understand why → record a decision → ask follow-up questions.

Anything that does not support that story is optional or postponed.

## 2. Success criteria

| # | Criterion |
|---|---|
| 1 | A sample CSV or Excel file imports, and bad rows are reported with row numbers and reasons |
| 2 | Dashboard totals equal the totals computed directly in SQL |
| 3 | Injected duplicates are all flagged |
| 4 | Every flag shows a score, a level, reasons and the related records |
| 5 | A reviewer can change status and add a note, and re-running detection keeps both |
| 6 | The AI investigator cites only references that exist in the database |
| 7 | The app works with no LLM key (template explanations) |
| 8 | The public URL works at ₹0/month |

## 3. Key decisions

| Decision | Choice | Reason |
|---|---|---|
| Application shape | One FastAPI service and one Vue SPA | Smallest thing to build and deploy |
| Tenancy | One organisation, one currency (INR) | Multi-tenancy touches every query |
| Invoices | One `invoices` table with a `sales`/`purchase` type | One service and one set of screens |
| Parties | One `parties` table for customers and suppliers | Same reason |
| Duplicates | Stored and flagged, not rejected by a unique constraint | A duplicate must exist to be investigated |
| Detection | Rules plus Isolation Forest | Rules are precise and explainable; the model finds unexpected combinations |
| XGBoost | Postponed | It needs labelled outcomes, which do not exist yet |
| LLM access | Fixed read-only query tools, no text-to-SQL | Prevents arbitrary queries and keeps answers checkable |
| LLM provider | Behind one interface, chosen by environment variable | Free tiers change often |
| File storage | Uploads are parsed and discarded; rows go to PostgreSQL | Free hosts have temporary disks, and one less service |
| Background work | FastAPI background task with a run-status record | No queue or worker to host |

## 4. Scope summary

See [FEATURES.md](FEATURES.md) for the full breakdown.

- **Must have:** import, invoices, payments, dashboard, rules, Isolation Forest, investigation centre, AI investigator, CSV export, login, deployment.
- **Optional:** bank matching screen, Excel report export, extra charts, dark mode.
- **Postponed:** XGBoost, multi-company, multi-currency, GST engine, OCR, accounting integrations, scheduled jobs, email alerts.

## 5. Risks and realistic expectations

| Risk | Impact | Mitigation |
|---|---|---|
| Ten modules in 2–3 days is a lot | Unfinished screens | Treat 3 days as the plan. Two days is possible only with the cut list in [PHASE_ROADMAP.md](PHASE_ROADMAP.md) |
| No labelled fraud data | Real-world accuracy cannot be measured | Report results on synthetic injected anomalies and say so |
| Synthetic evaluation is circular | Scores look better than reality | Rules match injected patterns by design; present it as a pipeline test |
| Isolation Forest flags rare but legitimate transactions | False positives | Cap model-only flags at Medium; keep a review status |
| New customers or suppliers have little history | Weak baselines | Require a minimum history before party-based rules apply |
| LLM free limits are small and change | Chat fails in a demo | Small tool outputs, caching of explanations, template fallback |
| Gemini free-tier data may be used to improve Google products | Privacy | Synthetic data only |
| Free backend and database sleep | First request can take about a minute | Loading message; open the app before a demo |
| Free tiers change | Deployment breaks later | Standard PostgreSQL and a plain ASGI app, so moving is easy |
| Learning while building | Slower progress | Short review at the end of each phase |
| Not an accounting system | Misplaced trust | No ledger, tax filing or audit claims |

## 6. Approval gate

Application setup starts only after this plan is approved. The first approved step is Phase 0 in [PHASE_ROADMAP.md](PHASE_ROADMAP.md).
