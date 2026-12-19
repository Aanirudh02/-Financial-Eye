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
  created_at: string
}

export interface PartyDetails {
  name: string
  tax_id: string | null
  email: string | null
  phone: string | null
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
