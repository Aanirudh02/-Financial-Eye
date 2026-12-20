# Phase 11 backlog: medium and low priority

Written 20 December 2026 at the owner's request: Phase 11 does the **high-priority** items only; everything below is noted here and left for later. Deployment is separate: see [DEPLOYMENT_TODO.md](DEPLOYMENT_TODO.md).

## What Phase 11 does now (high priority)

| Item | Why it is high |
|---|---|
| Reports API: sales and purchase registers, financial summary, flagged transactions, with filters and CSV export | A "Must" feature in [FEATURES.md](FEATURES.md); the data leaves the system, so it needs escaping, limits and an audit event |
| Report tests, including company isolation and roles | A new endpoint without isolation tests is not allowed (ENHANCEMENT_PLAN section 10) |
| Security review: every route needs sign-in, a company and the right role; every company table has row-level security; fixes | Cross-company leaks are the most serious risk |
| Input limits and a request body size cap | A public API must bound what it reads |
| Errors, headers and a production switch: no stack traces, no echoed input, security headers, `/docs` off in production | Information leaks |
| Secret and dependency checks | The repository is public |
| Final run: tests, lint, build, checkpoint | |

## Done after this note was written

**Phase 11b (21 December 2026, awaiting review):** the reports page with its browser check in light, dark and phone size, and a print layout (`ReportsView.vue`); per-user rate limits on import upload, attachment upload, detection runs (runs and training share one count), forecast runs and bank auto-match (`app/api/limits.py`, `tests/test_rate_limits.py`); the documentation refresh (README, ARCHITECTURE, DATABASE_SCHEMA, API_PLAN, PHASE_ROADMAP, PROJECT_OVERVIEW). The medium-priority rows below that are marked done are done; the rest stay open.

At the owner's request Excel export of reports was added (20 December 2026). The request id, access log (no bodies, tokens or query strings) and log level were built together with the error handling because they share one middleware.

## Medium priority (noted, not done)

| Item | Hours | Notes |
|---|---|---|
| **Reports page** in the Phase 7 style: report picker, filters (dates, party, status, level), totals, table with paging, export and print buttons | 1.25–1.75 | **Done in 11b.** |
| Browser check of the reports page in light, dark and phone size | 0.25–0.5 | **Done in 11b.** |
| Row-level security for `company_members`, `users` and `companies` | 1–1.5 | Needs the user id as a per-request database setting, with policies such as "my own memberships or my companies' members"; touches login and company management, so it needs its own migration and tests. Today the application guards these tables (tests in test_companies.py and test_security.py) |
| Rate limits on the other expensive routes: import upload, attachment upload, detection and forecast runs, bank auto-match | 0.25–0.5 | **Done in 11b.** Counts are in memory (single process) |
| Documentation refresh: README status line, API plan, ARCHITECTURE (MVP-era), DATABASE_SCHEMA main text (MVP), PHASE_ROADMAP (Phase 10 still "planned") | 0.5–0.75 | **Done in 11b** (the log of what was refreshed is in PROJECT_OVERVIEW section 13). |

## Low priority (noted, not done)

| Item | Notes |
|---|---|
| ~~Print layout for reports~~ | Done in 11b (header with filters and row range, all columns, always light). Prints the page's rows; the downloads hold every row |
| Shared rate-limit store | Needed only with more than one API process (deployment) |
| Scheduled or emailed reports, PDF reports | "Later" in FEATURES.md; email and server-made PDFs are not planned |
| Dependency audit as a CI job | Run once by hand in Phase 11; a CI job would fail on new advisories without a code change, so it is the owner's call |
| Component and end-to-end tests (Vitest, Playwright) | Postponed since the MVP |
| Manual bank match screen, risk distribution chart | Optional, never built |
| Seed 1234 figures for Phase 10 | Look once; never tune on it |
| Real-data test (UCI Online Retail II, public supplier payment files) | After the MVP; see CLAUDE.md Decisions |
| Forecast ranges cover about 75%, not 80% | Known limit (FORECASTING.md) |
