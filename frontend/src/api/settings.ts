import { apiGet, apiPut } from './client'

/** The amount above which a document needs approval, by kind; null means no limit. */
export interface ApprovalLimits {
  sales: string | null
  purchase: string | null
  in: string | null
  out: string | null
}

export const LIMIT_LABELS: Record<keyof ApprovalLimits, string> = {
  sales: 'Sales invoices',
  purchase: 'Purchase invoices',
  in: 'Payments received',
  out: 'Payments made',
}

export const getApprovalLimits = () => apiGet<ApprovalLimits>('/settings/approval-limits')
export const putApprovalLimits = (body: ApprovalLimits) =>
  apiPut<ApprovalLimits>('/settings/approval-limits', body)
