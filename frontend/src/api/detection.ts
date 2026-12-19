import { apiGet, apiPost, type Page } from './client'

export type RunStatus = 'running' | 'done' | 'failed'

export interface DetectionRun {
  id: number
  status: RunStatus
  started_at: string
  finished_at: string | null
  records_scored: number
  alerts_raised: number
  error: string | null
  summary: {
    by_level: Record<'high' | 'medium' | 'low', number>
    signals_by_code: Record<string, number>
    model_scored: Record<string, number>
  } | null
  params: Record<string, unknown>
}

export const startRun = () => apiPost<DetectionRun>('/detection/runs', {})
export const getRun = (id: number) => apiGet<DetectionRun>(`/detection/runs/${id}`)
export const listRuns = (page = 1, pageSize = 10) =>
  apiGet<Page<DetectionRun>>('/detection/runs', { page, page_size: pageSize })

/** Plain names for signal codes (docs/ML_PIPELINE.md). */
export const SIGNAL_NAMES: Record<string, string> = {
  DUP_INVOICE_EXACT: 'Invoice entered twice (same number and total)',
  DUP_INVOICE_NEAR: 'Same total billed again under a new number',
  DUP_PAYMENT_REF: 'Payment recorded twice (same reference)',
  DUP_PAYMENT_NEAR: 'Same amount paid again within days',
  AMOUNT_OUTLIER: "Amount far above the party's usual",
  FREQ_BURST: 'Burst of invoices from one party',
  NEW_PARTY_LARGE: 'New party with a large invoice',
  DISCOUNT_UNUSUAL: 'Unusually large discount',
  PRICE_VARIATION: "Unit price far from the item's usual",
  ML_ANOMALY: 'Unusual pattern (model)',
  NEAR_APPROVAL_LIMIT: 'Just below an approval limit',
  SUPPLIER_PRICE_HIGH: 'Price far above other suppliers',
  RELATED_PARTY: 'Related party',
  BEHAVIOUR_SHIFT: "Party's behaviour has shifted",
  PAYMENT_BURST: 'Burst of payments',
  PURCHASE_UNUSUAL: 'Item or quantity new for this supplier',
}
