# Forecasting (Phase 10)

Monthly sales, purchases and cash for the next six months, with a range, the error the method made on the past, and a comparison of every stored forecast with what happened. Everything is an **estimate**: the page says so, and no figure appears without its range or its tested error.

Code: `backend/app/forecast/` (methods, books, cash, engine), `backend/app/services/forecasts.py` and `behaviour.py`, `backend/app/api/v1/forecast.py`. Evaluation: `backend/scripts/evaluate_forecast.py`. Page: `frontend/src/views/ForecastView.vue`.

## 1. What is forecast

| Series | Meaning | Method |
|---|---|---|
| `sales`, `purchases` | Invoices issued in the month (cancelled ones count nowhere) | The best of three methods, chosen by backtest (section 2) |
| `cash_in`, `cash_out` | Money received and paid in the month | Open invoices plus expected new invoices (section 4), or a direct forecast of the payments if that did better in the backtest |
| `cash_balance` | Expected balance at the end of the month | Opening balance + actual net cash since its date + forecast net cash. Only when an admin has entered an opening balance |

A forecast is made from the books **as of a day** (normally today). The history is the complete months before the month that contains that day; that month is the first forecast month. For sales and purchases the first month is a whole month. For cash in and out the first month is only what is still to come after the day (money already received this month is not forecast, it has happened).

## 2. Methods and how one is chosen

Three methods, about 120 lines of NumPy, no new library (`app/forecast/methods.py`):

- **Moving average:** the mean of the last 6 months, held flat.
- **Holt's linear trend:** a smoothed level and slope; its two smoothing weights are fitted to the history by trying 45 pairs at once.
- **Same month last year:** offered only with 24 or more months of history.

The last 6 months are held back. Each method is fitted on the earlier months and forecasts those 6; the **lowest mean absolute error** wins. A more complex method must beat a simpler one by **30%** (`SIMPLER_MARGIN`), because six months are few and a lucky fit should not replace a plain average. Without this margin the choice made things worse: on seed 42, sales error went from 13.3% (a plain moving average) to 17.2% (method chosen by backtest, no margin). The margin was chosen on seed 42 and checked on seed 7 (sections 5 and 6).

Short histories: with 12 or more months the method is chosen as above. With 3 to 11 months there is no way to hold six back, so a flat average is used and the page says "no way to test it". With fewer than 3 months there is no forecast.

## 3. Ranges

The range is not a formula. It is the 5th to 95th percentile of the errors the chosen method actually made on the series' own past (rolling origin: forecast from every earlier month, up to 6 months ahead, and record how far off it was). A hard-to-predict series therefore gets a wide range, a flat one a narrow one. With fewer than 8 past errors the range comes from the spread of the history instead. Forecasts and lows are never below zero (except the balance).

Measured coverage (share of months that fell inside the range) is in section 6. It averages about 75% over the four series and both seeds (53% to 87% in single cases), below the 80% aimed for: **read the range as "about three months in four"**, not as a guarantee.

## 4. Cash: from open invoices and new ones

For each side (receipts from sales, payments for purchases) two parts are added month by month (`app/forecast/cash.py`):

- **Known part:** every open invoice (unpaid or partly paid, balance only) is expected on its due date plus that party's usual delay: the average days past the due date over its settled invoices, early counted as zero. This is the figure on the party's profile (a test checks they are equal). A party with fewer than 3 settled invoices uses its side's average. An invoice already past its expected day goes into the first month. An invoice **more than 90 days past even its expected day is not counted**; the page reports its amount and count, because in the generated data none of them is ever paid and in real books they are probably disputed or forgotten.
- **New part:** the forecast of invoices not yet issued (the sales or purchases forecast above), spread over the following months by the company's **collection pattern**: of every rupee invoiced in a month, the share paid in that month, the next, and so on for 6 months, learned from the 12 invoice months that ended at least 6 months before. What is never paid within 6 months is not in the pattern. For the first month only the part of the forecast not yet invoiced counts (what is already invoiced is in the known part).

No pattern can be learned with fewer than 3 such months; then a direct forecast of the payments is used.

The cash method for each series is chosen by the same kind of backtest: the open-invoices method is made at the end of each of the last 6 months from the books **as they stood that day**, and compared with the direct forecast of the payments (the method the series would have had otherwise). The open-invoices method is used when its error over the 6 months is no larger.

## 5. The books as of a day

`app/forecast/books.py` holds invoices and allocations in memory and answers every question for a cutoff date: invoices dated up to it, payments dated up to it (a payment counts on its payment date, not the day it was typed). Open balances, settled dates, delays and the collection pattern for a past day are therefore what they were then. Tests change records after a cutoff and check nothing before it moves. One hindsight remains: when an invoice was cancelled is not recorded, so invoices cancelled later never appear in a past view.

## 6. Evaluation

Protocol (as for detection, `docs/ENHANCEMENT_PLAN.md` section 6): seed 42 to develop, seed 7 to choose between methods, seed 1234 for final numbers (looked at once; **not looked at in Phase 10**). Companies are generated with 36 months (`generate_data --months 36`): months 1 to 24 train, 25 to 30 validate, 31 to 36 test. A forecast is made at the start of each month from month 19 to month 31 (13 origins, 78 forecast months per series) using only records dated before it, and its months are compared with what followed. Run `python -m scripts.evaluate_forecast --seed 42` (about two minutes a company, uses the test database and rolls back).

Measures: **WAPE** is the sum of absolute errors divided by the sum of what happened (lower is better). **Bias** is the average of what happened minus what was predicted. **Coverage** is the share of months inside the range.

Setup: companies of 36 months, a forecast made at the start of each month 19 to 31 (13 origins, 6 months each, 78 months per series); only records before each origin are used. Seed 42 was used to develop, seed 7 to choose between settings (the 30% margin and the 5th to 95th percentile range), seed 1234 was **not looked at**. Run with `python -m scripts.evaluate_forecast --seed 42 [--size medium]`.

Error = WAPE (sum of absolute errors over the sum of actual values; lower is better) of what the page would have shown. "Plain MA" is a fixed 6-month moving average for comparison. Cash lines also show the direct forecast of the payments.

| Seed, size | Series | Chosen | WAPE | Plain MA / direct | Range coverage |
|---|---|---|---|---|---|
| 42 large | sales | moving average | 13.3% | 13.3% | 78% |
| 42 large | purchases | moving average | 15.4% | 15.4% | 86% |
| 42 large | money in | open invoices + new | 11.3% | direct 10.9% | 79% |
| 42 large | money out | open invoices + new | 18.3% | direct 18.8% | 81% |
| 7 large | sales | moving average | 13.5% | 12.7% | 68% |
| 7 large | purchases | moving average | 19.5% | 19.5% | 76% |
| 7 large | money in | open invoices + new | 15.5% | direct 16.5% | 82% |
| 7 large | money out | open invoices + new | 19.8% | direct 21.2% | 68% |
| 42 medium | sales | moving average | 17.1% | 16.4% | 85% |
| 42 medium | purchases | moving average | 21.9% | 19.0% | 78% |
| 42 medium | money in | open invoices + new | 20.0% | direct 20.1% | 87% |
| 42 medium | money out | open invoices + new | 16.2% | direct 15.4% | 71% |
| 7 medium | sales | moving average | 33.3% | 33.3% | 65% |
| 7 medium | purchases | moving average | 31.4% | 26.6% | 85% |
| 7 medium | money in | open invoices + new | 48.5% | direct 40.1% | 53% |
| 7 medium | money out | open invoices + new | 22.2% | direct 19.3% | 82% |

(Chosen = the method the page used most often over the 13 origins; the figures are of the choice made at each origin. The single-origin validation and test windows are in the script's output; one 6-month origin is too noisy to judge by.)

What this says, plainly:

- A plain moving average is about as good as anything on these companies, because their sales have no trend or season. The selection never beats it clearly; the 30% margin only limits the harm a lucky holdout can do (without it, Holt's method sometimes won and lost to the moving average, 17.2% against 13.3% on seed 42 sales).
- Open invoices plus new ones and the direct forecast of the payments are about equal, with no consistent winner; the page picks by the backtest.
- The worst case is money in for the medium company on seed 7: 48.5% error and 53% coverage (a direct trend forecast was chosen at 4 of the 13 origins and missed).
- The known part of the cash forecast overshoots by 5% to 18%: some open invoices are never paid within six months. Invoices more than 90 days past their expected day are left out (in the generated data none of them is ever paid) and reported.
- Run time for one company is about a second.

## 7. Other figures on the Forecast page

- **How customers pay:** per customer, days late (average, share paid late, last 6 months against earlier, "paying slower/faster" when the change is 5 days or more), open and overdue amounts; and, for the company, the overdue receivables and payables at each of the last 12 month ends (reconstructed with the books as of each day).
- **Supplier prices:** per item (top 10 by spend), the unit price before discounts, averaged by quantity over all suppliers each month, and the change of the last 3 months against the same months a year earlier (or the first 3 months on record when there is less than a year).
- **Actual and predicted:** every run is stored (append-only: the app's database login can insert and read, not update or delete). Once a month has finished, the forecast made *before the month began* (the latest such run) is set against the real figure, with the error, whether it fell inside the range, and how many months ahead it was made. A forecast made during the month is never used for that month.
- **Consolidated:** the sum of the latest stored forecast of each of the user's own companies (read-only). Ranges are added in quadrature, which assumes the companies' errors are independent. The balance is added up only when every company in the sum has an opening balance.

## 8. Limits

- The forecast knows only the books: no known future events (a price rise, a big contract, a holiday), no cash that never passes through an invoice or payment (salaries, tax, loans).
- Short histories give weak forecasts; the page says how many months there are and, below 12, that the method could not be tested.
- The expected balance is only as right as the opening balance a person typed in.
- The generated companies have no trend or seasonality in their sales (invoices arrive at random through the months), so these evaluations cannot show a trend or season method earning its place; they show that the choice does no harm. Real books with a trend or a season are expected to favour Holt's method or the same month last year, and the 30% margin lets a clear signal through (a straight line is forecast exactly).
- A past view is built from the dates on records, not from when they were typed in, so a payment dated in the past but entered later shows in a past view. Cancelled invoices are left out of every view (a small hindsight).
