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
    /** Only when the run learned from closed cases: a new version, or why there is none. */
    training?: Partial<Record<ModelKind, { version: number | null; skipped: string | null }>> | null
  } | null
  params: Record<string, unknown>
  model_versions: Partial<Record<ModelKind, number>>
}

export type ModelKind = 'isolation_forest' | 'statistical' | 'aggregator' | 'supervised'

export const MODEL_NAMES: Record<ModelKind, string> = {
  isolation_forest: 'Unusual pattern model',
  statistical: 'Statistical check',
  aggregator: 'Signal weights',
  supervised: 'Learned model',
}

/** One ranking, measured on closed cases it had not learned from. */
export interface ModelCheck {
  pr_auc: number
  pr_auc_range: [number, number]
  precision_at_k: number
}

export interface ModelVersion {
  id: number
  kind: ModelKind
  version: number
  status: 'candidate' | 'active' | 'retired'
  trained_at: string
  train_from: string | null
  train_to: string | null
  activated_at: string | null
  code_version: string
  metrics: {
    cases: number
    cases_real: number
    checked_on: number
    checked_real: number
    k: number
    new: ModelCheck
    current: ModelCheck
    not_worse: boolean
  } | null
  can_activate: boolean
}

export interface DetectionModels {
  cases: {
    closed: number
    real: number
    false_alarm: number
    needed: number
    needed_real: number
    needed_false_alarm: number
  }
  weights: {
    code: string
    standard: number
    in_use: number
    candidate: number | null
    closed: number
    real: number
  }[]
  versions: ModelVersion[]
}

export const getModels = () => apiGet<DetectionModels>('/detection/models')
/** A detection run that first learns new versions from the closed cases. */
export const trainModels = () => apiPost<DetectionRun>('/detection/models/train', {})
export const activateModel = (id: number) =>
  apiPost<ModelVersion>(`/detection/models/${id}/activate`, {})
export const switchOffModel = (id: number) =>
  apiPost<ModelVersion>(`/detection/models/${id}/switch-off`, {})

/** The learned model's entry among an alert's signals: it sets the score, it is no reason. */
export const LEARNED_CODE = 'REVIEW_MODEL'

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
  STAT_OUTLIER: 'Figure far outside the usual range',
  NEAR_APPROVAL_LIMIT: 'Just below an approval limit',
  SUPPLIER_PRICE_HIGH: 'Price far above other suppliers',
  RELATED_PARTY: 'Related party',
  BEHAVIOUR_SHIFT: "Party's behaviour has shifted",
  PAYMENT_BURST: 'Burst of payments',
  PURCHASE_UNUSUAL: 'Item or quantity new for this supplier',
}
