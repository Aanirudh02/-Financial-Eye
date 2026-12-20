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
| Row-level security for `company_members`, `users` and `companies` | **3–5** (re-estimated in 11b; was 1–1.5) | Needs the user id as a per-request database setting, with policies such as "my own memberships or my companies' members"; touches login and company management, so it needs its own migration and tests. Today the application guards these tables (tests in test_companies.py and test_security.py) |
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

## Row-level security for `company_members`, `users` and `companies`: what the analysis found (21 December 2026)

Analysed in Phase 11b and **not built**. The accepted exception stands. Why it is bigger than first estimated:

- **Settings.** Policies need per-request settings besides `app.company_ids`: the signed-in user's id (set from the verified token before the user is loaded), a superuser flag (set after), and a one-email lookup setting for the two places that must find a user they cannot yet see (login, and a company admin adding an existing user by email).
- **Policies.** `company_members`: own rows, rows of the scoped companies, all for a superuser. `companies`: scoped companies, companies the user belongs to, all for a superuser; writes by superusers only. `users`: own row, one looked-up email, members of the scoped companies, history authors; insert and update by superusers only. Avoid a policy that reads its own table (PostgreSQL reports infinite recursion); `FORCE` also applies to the table owner, so a `SECURITY DEFINER` function does not escape it.
- **History authors.** Case notes, attachments and the audit trail join to `users` for the author's email (`services/alerts.py`, `services/audit.py`; forecast runs read the author too). A member who was removed from the company would vanish from those lists unless the `users` policy also lets a company see anyone who appears in its own notes, attachments, audit events, assignments or forecast runs. Each new column that points at `users` would then need a policy entry; a test should list the foreign keys to `users` and fail on one the policy does not cover.
- **Routes that need a scope.** The company-management routes take the company from the path, not the header, so after the "may this user manage it" check they must scope the session to that company (members, member counts, role changes); `list_companies` must scope to the companies the user administers.
- **Scripts and tests.** `scripts/create_user`, `load_generated`, `evaluate_*` and nearly every test fixture create users or companies with no scope. They need a "system" scope (the superuser setting). In tests the shared session keeps whatever scope the last request set, so the API's per-request user settings must be restored after each request, or direct fixture calls after a request will fail.
- **Tests to write.** `test_rls.py`: an unfiltered query on each table sees only what the policy allows, per user and per scope; a login lookup sees one row; a removed member's notes still show an author. `test_security.py`: `NOT_FORCED` empties and the "every policy is tied to the request's companies" check learns the new settings.

Do it only with its own migration `0009` and with a review of the history-author rule, because that rule is a product decision (should a former member's name stay on old notes?).
