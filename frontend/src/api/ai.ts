import { apiGet, apiPost } from './client'
import type { Alert } from './alerts'
import type { PartySummary } from './finance'

export interface AiPoint {
  text: string
  cites: string[]
}

export interface Citation {
  number: number
  ref_code: string
  entity_type: 'invoice' | 'payment'
  id: number
  label: string
}

/** AI text as the server checked it. Always rendered as plain text, never as HTML. */
export interface AiResult {
  id: number | null
  kind: 'explanation' | 'answer' | 'report'
  text: { summary: string; points: AiPoint[]; caveats: string[] }
  source: 'ai' | 'template'
  model: string
  notice: string | null
  citations: Citation[]
  created_at: string | null
}

export interface AssistantStatus {
  available: boolean
  model: string | null
  used_today: number
  daily_cap: number
}

export interface CaseReport {
  case: Alert
  party: PartySummary | null
  narrative: AiResult
  generated_on: string
}

export const explainAlert = (id: number, refresh = false) =>
  apiPost<AiResult>(`/alerts/${id}/explain${refresh ? '?refresh=true' : ''}`, undefined)
export const caseReport = (id: number) => apiPost<CaseReport>(`/alerts/${id}/report`, undefined)
export const assistantStatus = () => apiGet<AssistantStatus>('/assistant/status')
export const askAssistant = (question: string) =>
  apiPost<AiResult>('/assistant/ask', { question })

export const recordLink = (citation: Citation) =>
  `/${citation.entity_type === 'invoice' ? 'invoices' : 'payments'}/${citation.id}`
