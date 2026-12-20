import { apiGet, apiPost, apiPut } from './client'

export type SeriesName = 'sales' | 'purchases' | 'cash_in' | 'cash_out' | 'cash_balance'

export interface OpeningBalance {
  amount: string | null
  as_of: string | null
}

export interface ForecastPoint {
  month: string
  predicted: string
  low: string
  high: string
  /** What has happened in the month so far; null before it begins. */
  actual: string | null
  complete: boolean
}

export interface Backtest {
  months: string[]
  actual: string[]
  predicted: string[]
  low: string[] | null
  high: string[] | null
  mae: string
  wape: number | null
  coverage: number | null
  /** Each method's mean absolute error over the same months. */
  candidates: Record<string, string>
}

export interface SeriesForecast {
  series: SeriesName
  label: string
  method: string
  method_label: string
  note: string | null
  months_of_history: number
  history: { month: string; actual: string }[]
  points: ForecastPoint[]
  backtest: Backtest | null
}

export interface CashDetail {
  known: string[]
  future: string[]
  open_invoices: number
  left_out_long_overdue: string
  left_out_count: number
  collection_pattern: number[] | null
}

export interface ForecastRun {
  id: number
  created_at: string
  as_of: string
  horizon_months: number
  history_months: number
  made_by: string | null
}

export interface Forecast {
  run: ForecastRun | null
  stale: boolean
  opening_balance: OpeningBalance | null
  opening_changed: boolean
  months: string[]
  series: SeriesForecast[]
  cash: Partial<Record<SeriesName, CashDetail>>
  notes: string[]
}

export interface ComparisonRow {
  series: SeriesName
  month: string
  predicted: string
  low: string
  high: string
  actual: string
  error: string
  within_range: boolean
  made_on: string
  lead_months: number
  run_id: number
}

export interface ComparisonSummary {
  series: SeriesName
  label: string
  months: number
  mae: string
  wape: number | null
  bias: string
  in_range: number
}

export interface Comparison {
  summary: ComparisonSummary[]
  rows: ComparisonRow[]
}

export interface ConsolidatedForecast {
  companies: {
    company: { id: number; code: string; name: string }
    run_id: number | null
    as_of: string | null
    stale: boolean
    has_balance: boolean
  }[]
  months: string[]
  series: {
    series: SeriesName
    label: string
    history: { month: string; actual: string }[]
    points: { month: string; predicted: string; low: string; high: string; companies: number }[]
  }[]
  notes: string[]
}

export interface CustomerBehaviour {
  party: { id: number; code: string; name: string }
  settled: number
  average_days_late: number | null
  share_paid_late: number | null
  recent_days_late: number | null
  earlier_days_late: number | null
  open_amount: string
  overdue_amount: string
  trend: 'slower' | 'faster' | 'steady' | null
}

export interface PaymentBehaviour {
  as_of: string
  customers: CustomerBehaviour[]
  overdue_trend: {
    month: string
    receivable_open: string
    receivable_overdue: string
    payable_open: string
    payable_overdue: string
  }[]
  average_days_late: number | null
  note: string | null
}

export interface PriceTrend {
  item: string
  suppliers: number
  lines: number
  spend: string
  first_price: string
  latest_price: string
  change_pct: number | null
  compared: string
  months: { month: string; price: string; quantity: string }[]
}

export const getForecast = () => apiGet<Forecast>('/forecast/latest')
export const makeForecast = () => apiPost<Forecast>('/forecast/runs', {})
export const getComparison = () => apiGet<Comparison>('/forecast/comparison')
export const getConsolidatedForecast = () =>
  apiGet<ConsolidatedForecast>('/forecast/consolidated')
export const getPaymentBehaviour = () => apiGet<PaymentBehaviour>('/forecast/payment-behaviour')
export const getPriceTrends = () =>
  apiGet<{ as_of: string; items: PriceTrend[] }>('/forecast/price-trends')
export const getOpeningBalance = () => apiGet<OpeningBalance>('/settings/opening-balance')
export const putOpeningBalance = (body: OpeningBalance) =>
  apiPut<OpeningBalance>('/settings/opening-balance', body)

/** How the page names each method; the server sends a label too, this is for the backtest list. */
export const METHOD_NAMES: Record<string, string> = {
  moving_average: 'Moving average',
  holt: "Holt's trend",
  seasonal_naive: 'Same month last year',
  bottom_up: 'Open invoices + new ones',
  balance: 'Opening balance + cash',
}
