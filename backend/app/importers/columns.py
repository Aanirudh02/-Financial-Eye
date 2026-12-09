"""Columns of the import files, in template order.

The generator writes these and the importer reads them.

Invoices have one row per line item; the invoice fields repeat on each row of the same invoice.
Totals are not imported: they are computed from the lines (app/services/invoice_math.py).
"""

PARTY_COLUMNS = ["party_type", "code", "name", "tax_id", "email", "phone"]

INVOICE_COLUMNS = [
    "invoice_type",  # sales | purchase
    "party_code",
    "invoice_number",
    "invoice_date",
    "due_date",
    "tax_pct",  # one rate per invoice
    "item_description",
    "quantity",
    "unit_price",
    "discount_pct",  # per line, 0-100
]

PAYMENT_COLUMNS = [
    "direction",  # in (from a customer) | out (to a supplier)
    "party_code",
    "payment_date",
    "amount",
    "method",  # bank | upi | cash | cheque | card
    "external_reference",  # UTR, UPI or cheque number
    "invoice_number",  # optional: the invoice this payment settles
]

BANK_TRANSACTION_COLUMNS = ["txn_date", "description", "external_reference", "amount", "direction"]
