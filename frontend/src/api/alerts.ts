import type { AiResult } from './ai'
import { apiDownload, apiGet, apiPatch, apiPost, apiUpload, type Page } from './client'

export type AlertLevel = 'high' | 'medium' | 'low'
export type AlertStatus = 'open' | 'in_review' | 'resolved' | 'false_alarm'
export type AlertOutcome = 'duplicate_entry' | 'pricing_error' | 'suspected_fraud' | 'other_issue'

export const STATUS_NAMES: Record<AlertStatus, string> = {
  open: 'Open',
  in_review: 'In review',
  resolved: 'Resolved',
  false_alarm: 'False alarm',
}
export const OUTCOME_NAMES: Record<AlertOutcome, string> = {
  duplicate_entry: 'Duplicate entry',
  pricing_error: 'Pricing error',
  suspected_fraud: 'Suspected fraud',
  other_issue: 'Other issue',
}

export interface PartyRef {
  id: number
  code: string
  name: string
  party_type: 'customer' | 'supplier'
}

export interface AlertRecord {
  entity_type: 'invoice' | 'payment'
  id: number
  ref_code: string
  kind: string
  party: PartyRef
  date: string
  amount: string
  number: string | null
  detail: string
}

export interface Reason {
  code: string
  source: 'rule' | 'ml'
  points: number
  message: string
}

export interface Person {
  id: number
  email: string
}

export interface AlertSummary {
  id: number
  risk_score: number
  risk_level: AlertLevel
  status: AlertStatus
  outcome: AlertOutcome | null
  is_active: boolean
  record: AlertRecord | null
  reasons: Reason[]
  note_count: number
  assignee: Person | null
  assigned_at: string | null
  closed_at: string | null
  created_at: string
}

export interface Signal extends Reason {
  evidence: Record<string, unknown>
}

export interface RelatedRecord {
  entity_type: 'invoice' | 'payment'
  id: number
  ref_code: string
  kind: string
  party: PartyRef
  date: string
  amount: string
  number: string | null
}

export interface Note {
  id: number
  note: string
  author: string
  created_at: string
}

export interface Attachment {
  id: number
  file_name: string
  content_type: string
  size_bytes: number
  uploaded_by: string
  created_at: string
}

export interface HistoryEvent {
  id: number
  at: string
  action: string
  user: string | null
  summary: string
  details: Record<string, unknown>
}

export interface Alert extends AlertSummary {
  last_run_id: number
  signals: Signal[]
  related: RelatedRecord[]
  notes: Note[]
  attachments: Attachment[]
  history: HistoryEvent[]
  can_edit: boolean
  /** the cached AI explanation, if there is one */
  explanation: AiResult | null
}

export interface Assignee {
  id: number
  email: string
  role: string
}

export interface AlertQuery {
  level?: AlertLevel[]
  status?: AlertStatus[]
  assignee?: string
  party_id?: number
  type?: 'invoice' | 'payment'
  code?: string
  q?: string
  date_from?: string
  date_to?: string
  include_inactive?: boolean
  sort?: string
  page?: number
  page_size?: number
}

export interface AlertChange {
  status?: AlertStatus
  assigned_to?: number | null
  outcome?: AlertOutcome
  note?: string
}

export const listAlerts = (query: AlertQuery) =>
  apiGet<Page<AlertSummary>>('/alerts', { ...query, include_inactive: query.include_inactive ? 'true' : undefined })
export const getAlert = (id: number) => apiGet<Alert>(`/alerts/${id}`)
export const updateAlert = (id: number, body: AlertChange) => apiPatch<Alert>(`/alerts/${id}`, body)
export const addNote = (id: number, note: string) => apiPost<Note>(`/alerts/${id}/notes`, { note })
export const listAssignees = () => apiGet<Assignee[]>('/alerts/assignees')
export const listPartyAlerts = (partyId: number, page = 1, pageSize = 10) =>
  apiGet<Page<AlertSummary>>(`/parties/${partyId}/alerts`, { page, page_size: pageSize })

export function uploadAttachment(id: number, file: File) {
  const form = new FormData()
  form.append('file', file)
  return apiUpload<Attachment>(`/alerts/${id}/attachments`, form)
}
export const downloadAttachment = (alertId: number, attachmentId: number) =>
  apiDownload(`/alerts/${alertId}/attachments/${attachmentId}`)
