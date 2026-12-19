# Features

**Must** = part of the MVP. **Optional** = only if the Must list is finished. **Later** = after the MVP.

## 1. Financial data management

| Feature | Priority |
|---|---|
| CSV and Excel (`.xlsx`) import for parties, invoices, payments, bank transactions | Must |
| Fixed downloadable templates | Must |
| Row-level validation with row number and reason | Must |
| Cleaning: trim text, parse dates and amounts, normalise names and invoice numbers | Must |
| Block re-import of an identical file | Must |
| Customer and supplier records | Must |
| Column mapping screen for arbitrary files | Later |

## 2. Sales invoices

| Feature | Priority |
|---|---|
| Create, view, edit, cancel, with line items | Must |
| Unpaid, partially paid, paid; outstanding and overdue | Must |
| Search and filter by customer, date, status | Must |
| Customer-wise sales summary | Must |
| PDF invoice, credit notes | Later |

## 3. Purchase invoices

| Feature | Priority |
|---|---|
| Create, view, edit, cancel (same screens as sales) | Must |
| Payment tracking | Must |
| Supplier-wise purchase summary | Must |
| Unusual purchase amount flag | Must |
| Purchase orders and approvals | Later |

## 4. Payments

| Feature | Priority |
|---|---|
| Record incoming and outgoing payments and allocate them to invoices | Must |
| Import bank transactions | Must |
| Auto-match bank transactions on amount, date window and reference | Must |
| Duplicate payment detection | Must |
| Receivables and payables with ageing buckets | Must |
| Manual match/unmatch screen | Optional |
| Live bank feeds | Later |

## 5. Dashboard

| Feature | Priority |
|---|---|
| Total sales, purchases, receivables, payables, overdue, open flags | Must |
| Monthly sales vs purchases chart | Must |
| Money received vs money paid chart | Must |
| Date range filter; click a figure to open the filtered list | Must |
| Top customers and suppliers, risk distribution | Optional |
| Custom dashboards, forecasting | Later |

"Income vs expenditure" means cash received vs cash paid. It is not a profit and loss statement.

## 6. ML anomaly detection

| Feature | Priority |
|---|---|
| Isolation Forest over invoices and payments | Must |
| Risk score 0–100 with High / Medium / Low | Must |
| Unusual amount and frequency features | Must |
| Run on demand, with run history | Must |
| Automatic run after each import | Optional |
| Scores learned from reviewer decisions, per company, switched on by an admin | Must (Phase 9) |

## 7. Fraud and duplicate detection

| Feature | Priority |
|---|---|
| Exact and near-duplicate invoices | Must |
| Duplicate payments | Must |
| Unusual discount and unit price variation | Must |
| Burst of activity for one party; new party with a large transaction | Must |
| Fuzzy matching of near-identical party names | Optional |
| Network analysis across parties and bank accounts | Later |

## 8. Investigation centre

| Feature | Priority |
|---|---|
| Queue sorted by risk, filtered by level, type, status | Must |
| Detail: record, reasons, evidence, related records | Must |
| Status: Open, In review, Confirmed issue, Dismissed | Must |
| Timestamped notes | Must |
| Assignment and notifications | Later |

## 9. AI financial investigator

| Feature | Priority |
|---|---|
| "Explain this flag" button | Must |
| Question box over records and flags, with references | Must |
| Summary of current suspicious patterns | Must |
| Template explanation when the LLM is unavailable | Must |
| Saved conversations, streaming replies | Later |

## 10. Reports

| Feature | Priority |
|---|---|
| Sales, purchase and suspicious transaction reports with filters | Must |
| CSV export of filtered results | Must |
| Excel export | Optional |
| PDF reports, scheduled email | Later |
