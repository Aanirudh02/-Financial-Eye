import type { Role } from '../stores/auth'
import { apiDelete, apiGet, apiPatch, apiPost } from './client'
import type { DashboardSummary } from './finance'

export interface CompanyRef {
  id: number
  code: string
  name: string
}

export interface Company extends CompanyRef {
  is_active: boolean
  member_count: number
  created_at: string
}

export interface Member {
  user_id: number
  email: string
  role: Role
  created_at: string
}

export interface ConsolidatedSummary {
  total: DashboardSummary
  companies: { company: CompanyRef; summary: DashboardSummary }[]
}

/** Companies the user can manage: all for a superuser, else those they are admin of. */
export const listCompanies = () => apiGet<Company[]>('/companies')
export const createCompany = (body: { code: string; name: string }) =>
  apiPost<Company>('/companies', body)
export const updateCompany = (id: number, body: { name?: string; is_active?: boolean }) =>
  apiPatch<Company>(`/companies/${id}`, body)

export const listMembers = (companyId: number) =>
  apiGet<Member[]>(`/companies/${companyId}/members`)
export const addMember = (companyId: number, body: { email: string; role: Role }) =>
  apiPost<Member>(`/companies/${companyId}/members`, body)
export const changeRole = (companyId: number, userId: number, role: Role) =>
  apiPatch<Member>(`/companies/${companyId}/members/${userId}`, { role })
export const removeMember = (companyId: number, userId: number) =>
  apiDelete(`/companies/${companyId}/members/${userId}`)
