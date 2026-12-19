import { apiDelete, apiGet, apiPatch, apiPost, type Page } from './client'

export type PartyType = 'customer' | 'supplier'

export interface Party {
  id: number
  party_type: PartyType
  code: string
  name: string
  tax_id: string | null
  email: string | null
  phone: string | null
  /** Declared by the company: dealings with this party deserve a second look. */
  is_related_party: boolean
  related_note: string | null
  created_at: string
}

export interface PartyDetails {
  name: string
  tax_id: string | null
  email: string | null
  phone: string | null
  is_related_party?: boolean
  related_note?: string | null
}

export interface PartyCreate extends PartyDetails {
  party_type: PartyType
  code: string
}

export interface PartyQuery {
  type?: PartyType
  q?: string
  sort?: string
  page?: number
  page_size?: number
}

export const getParty = (id: number) => apiGet<Party>(`/parties/${id}`)
export const listParties = (query: PartyQuery) => apiGet<Page<Party>>('/parties', { ...query })
export const createParty = (body: PartyCreate) => apiPost<Party>('/parties', body)
export const updateParty = (id: number, body: PartyDetails) =>
  apiPatch<Party>(`/parties/${id}`, body)
/** Refused (409) when the party has any invoice or payment. */
export const deleteParty = (id: number) => apiDelete(`/parties/${id}`)

export interface ProfileMonth {
  month: string
  due: number
  late: number
  average_days_late: number | null
}

export interface ProfileItem {
  item: string
  lines: number
  first_price: string
  latest_price: string
  latest_date: string
  change_pct: number | null
  others_median_price: string | null
  others_suppliers: number
  versus_others_pct: number | null
}

export interface ProfileAlerts {
  total: number
  active: number
  by_level: Partial<Record<'high' | 'medium' | 'low', number>>
  by_signal: Record<string, number>
  by_outcome: Record<string, number>
  false_alarms: number
}

export interface PartyProfile {
  party: { id: number; code: string; name: string; party_type: PartyType }
  as_of: string
  is_related_party: boolean
  related_note: string | null
  first_activity: string | null
  last_activity: string | null
  invoice_count: number
  average_invoice: string | null
  median_invoice: string | null
  largest_invoice: string | null
  settled_count: number
  average_days_late: number | null
  share_paid_late: number | null
  open_overdue_count: number
  overdue_by_month: ProfileMonth[]
  items: ProfileItem[]
  alerts: ProfileAlerts
}

export const getPartyProfile = (id: number) => apiGet<PartyProfile>(`/parties/${id}/profile`)
