# Sample import files

Small, hand-made, synthetic files for trying the import page. Import them in this order:

1. `parties_sample.csv`: four parties with codes starting `DEMO-`. Imports cleanly.
2. `invoices_with_errors.csv`: three valid invoices and nine with deliberate mistakes.
   By default nothing is imported and every mistake is listed with its row number:

| Row | Mistake |
|---|---|
| 6 | Party `DEMO-C9` does not exist |
| 7 | A sales invoice for a supplier |
| 8 | Due date before the invoice date |
| 9 | Quantity 0 |
| 10 | Unit price with three decimal places |
| 11–12 | Two lines of one invoice with different tax rates |
| 13 | Month 13 |
| 14 | No item description, and a 120% discount |

Rows 2–5 are valid, and show a two-line invoice, DD/MM/YYYY dates, a price written as `"2,400.00"` and a blank discount.
Tick "Import the valid rows" to import just those three invoices.

For a full data set with known anomalies, run the generator (see the main README).
