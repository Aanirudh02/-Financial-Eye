import { apiGet, apiPost, apiPut, type Page } from './client'
import type { PartyType } from './parties'

/** Money arrives as a string such as "12500.00", to avoid rounding. */
export type Money = string

export type InvoiceType = 'sales' | 'purchase'
export type InvoiceStatus = 'unpaid' | 'partial' | 'paid' | 'cancelled'
export type Direction = 'in' | 'out'
export type Method = 'bank' | 'upi' | 'cash' | 'cheque' | 'card'

export const METHOD_NAMES: Record<Method, string> = {
  bank: 'Bank transfer',
  upi: 'UPI',
  cheque: 'Cheque',
  card: 'Card',
  cash: 'Cash',
}

export interface PartyRef {
  id: number
  code: string
  name: string
  party_type: PartyType
}

export interface RecordRef {
  id: number
  ref_code: string
}

export interface DuplicateWarning extends RecordRef {
  reason: string
}

// ---------- invoices ----------

export interface InvoiceSummary {
  id: number
  ref_code: string
  invoice_type: InvoiceType
  party: PartyRef
  invoice_number: string
  invoice_date: string
  due_date: string
  total: Money
  amount_paid: Money
  balance: Money
  status: InvoiceStatus
  is_overdue: boolean
  days_overdue: number
  created_at: string
}

export interface InvoiceItem {
  id: number
  description: string
  quantity: string
  unit_price: Money
  discount_pct: string
  line_total: Money
}

export interface Invoice extends InvoiceSummary {
  tax_pct: string
  subtotal: Money
  discount_amount: Money
  tax_amount: Money
  items: InvoiceItem[]
  allocations: { payment: RecordRef; payment_date: string; method: Method; amount: Money }[]
  import_batch_id: number | null
}

export interface InvoiceLineInput {
  description: string
  quantity: string
  unit_price: string
  discount_pct: string
}

export interface InvoiceInput {
  party_id: number
  invoice_number: string
  invoice_date: string
  due_date: string
  tax_pct: string
  items: InvoiceLineInput[]
}

export interface InvoiceSaved {
  invoice: Invoice
  warnings: DuplicateWarning[]
}

export interface InvoiceQuery {
  type?: InvoiceType
  party_id?: number
  status?: InvoiceStatus | InvoiceStatus[]
  overdue?: boolean
  q?: string
  date_from?: string
  date_to?: string
  sort?: string
  page?: number
  page_size?: number
}

export const listInvoices = (query: InvoiceQuery) =>
  apiGet<Page<InvoiceSummary>>('/invoices', { ...query, overdue: query.overdue?.toString() })
export const getInvoice = (id: number) => apiGet<Invoice>(`/invoices/${id}`)
export const createInvoice = (body: InvoiceInput & { invoice_type: InvoiceType }) =>
  apiPost<InvoiceSaved>('/invoices', body)
export const replaceInvoice = (id: number, body: InvoiceInput) =>
  apiPut<InvoiceSaved>(`/invoices/${id}`, body)
export const cancelInvoice = (id: number) => apiPost<Invoice>(`/invoices/${id}/cancel`, {})

// ---------- payments ----------

export interface PaymentSummary {
  id: number
  ref_code: string
  direction: Direction
  party: PartyRef
  payment_date: string
  amount: Money
  method: Method
  external_reference: string | null
  allocated: Money
  unallocated: Money
  created_at: string
}

export interface Payment extends PaymentSummary {
  allocations: { invoice: RecordRef; invoice_number: string; amount: Money }[]
  bank_transaction: RecordRef | null
  import_batch_id: number | null
}

export interface PaymentInput {
  direction: Direction
  party_id: number
  payment_date: string
  amount: string
  method: Method
  external_reference: string | null
  allocations: { invoice_id: number; amount: string }[]
}

export interface PaymentQuery {
  direction?: Direction
  party_id?: number
  method?: Method
  unallocated?: boolean
  q?: string
  date_from?: string
  date_to?: string
  sort?: string
  page?: number
  page_size?: number
}

export const listPayments = (query: PaymentQuery) =>
  apiGet<Page<PaymentSummary>>('/payments', {
    ...query,
    unallocated: query.unallocated?.toString(),
  })
export const getPayment = (id: number) => apiGet<Payment>(`/payments/${id}`)
export const createPayment = (body: PaymentInput) =>
  apiPost<{ payment: Payment; warnings: DuplicateWarning[] }>('/payments', body)

// ---------- bank ----------

export interface BankTransaction {
  id: number
  ref_code: string
  txn_date: string
  description: string | null
  external_reference: string | null
  amount: Money
  direction: Direction
  matched_payment: RecordRef | null
}

export interface BankQuery {
  matched?: boolean
  direction?: Direction
  q?: string
  page?: number
  page_size?: number
}

export const listBankTransactions = (query: BankQuery) =>
  apiGet<Page<BankTransaction>>('/bank-transactions', {
    ...query,
    matched: query.matched?.toString(),
  })
export const autoMatch = () =>
  apiPost<{ matched: number; still_unmatched: number }>('/bank-transactions/auto-match', {})

// ---------- dashboard ----------

export interface DateRange {
  date_from?: string
  date_to?: string
}

export interface DashboardSummary {
  date_from: string | null
  date_to: string | null
  as_of: string
  sales_total: Money
  sales_count: number
  purchases_total: Money
  purchases_count: number
  received_total: Money
  paid_total: Money
  receivables: Money
  payables: Money
  overdue_receivables: Money
  overdue_payables: Money
  overdue_sales_count: number
  overdue_purchases_count: number
  unallocated_received: Money
  unallocated_paid: Money
  open_flags: number
}

export interface MonthFigures {
  month: string
  sales: Money
  purchases: Money
  received: Money
  paid: Money
}

export type AgeBucket = 'current' | '1-30' | '31-60' | '61-90' | '90+'

export interface AgeingRow {
  bucket: AgeBucket
  amount: Money
  count: number
}

export interface TopParty {
  party: PartyRef
  invoiced: Money
  invoice_count: number
  outstanding: Money
}

export interface PartySummary {
  party: PartyRef
  as_of: string
  invoiced_total: Money
  invoice_count: number
  outstanding: Money
  overdue: Money
  open_invoice_count: number
  payments_total: Money
  payment_count: number
  unallocated: Money
  last_invoice_date: string | null
  last_payment_date: string | null
  open_flags: number
}

export const getSummary = (range: DateRange) =>
  apiGet<DashboardSummary>('/dashboard/summary', { ...range })
export const getMonthly = (range: DateRange) =>
  apiGet<{ months: MonthFigures[] }>('/dashboard/monthly', { ...range })
export const getAgeing = () =>
  apiGet<{ as_of: string; receivables: AgeingRow[]; payables: AgeingRow[] }>('/dashboard/ageing')
export const getTopParties = (type: PartyType, range: DateRange) =>
  apiGet<TopParty[]>('/dashboard/top-parties', { type, limit: 5, ...range })
export const getPartySummary = (id: number) => apiGet<PartySummary>(`/parties/${id}/summary`)

// ---------- consolidated: every company the user belongs to, added up ----------

export const getConsolidatedSummary = (range: DateRange) =>
  apiGet<import('./companies').ConsolidatedSummary>('/dashboard/consolidated/summary', {
    ...range,
  })
export const getConsolidatedMonthly = (range: DateRange) =>
  apiGet<{ months: MonthFigures[] }>('/dashboard/consolidated/monthly', { ...range })
export const getConsolidatedAgeing = () =>
  apiGet<{ as_of: string; receivables: AgeingRow[]; payables: AgeingRow[] }>(
    '/dashboard/consolidated/ageing',
  )
