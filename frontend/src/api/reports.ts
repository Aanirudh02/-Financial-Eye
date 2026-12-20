import { apiDownload, apiGet } from './client'

export type ReportName = 'sales' | 'purchases' | 'financial-summary' | 'suspicious'
export type CellKind = 'text' | 'money' | 'date' | 'int'
export type Cell = string | number | null

export interface ReportColumn {
  key: string
  label: string
  kind: CellKind
}

export interface ReportFigure {
  label: string
  value: string | number
  kind: 'money' | 'int' | 'text'
}

export interface ReportSection {
  title: string
  columns: ReportColumn[]
  rows: Cell[][]
  /** Rows in the whole report; `rows` holds only the requested page. */
  total_rows: number
}

export interface Report {
  name: ReportName
  title: string
  company: string
  as_of: string
  filters: ReportFigure[]
  figures: ReportFigure[]
  sections: ReportSection[]
  notes: string[]
  page: number
  page_size: number
}

export type FilterName = 'date_from' | 'date_to' | 'party_id' | 'status' | 'overdue' | 'level' | 'type'

/** Which filters each report accepts: the API refuses (422) any other. Same as the server's list. */
export const ACCEPTS: Record<ReportName, FilterName[]> = {
  sales: ['date_from', 'date_to', 'party_id', 'status', 'overdue'],
  purchases: ['date_from', 'date_to', 'party_id', 'status', 'overdue'],
  'financial-summary': ['date_from', 'date_to'],
  suspicious: ['date_from', 'date_to', 'party_id', 'status', 'level', 'type'],
}

export const REPORTS: { name: ReportName; label: string; text: string }[] = [
  { name: 'sales', label: 'Sales', text: 'Every sales invoice, with what was paid and what is still owed.' },
  { name: 'purchases', label: 'Purchases', text: 'Every purchase invoice, with what was paid and what is still owed.' },
  {
    name: 'financial-summary',
    label: 'Financial summary',
    text: 'Sales, purchases, money in and out, balances, ageing and the biggest customers and suppliers.',
  },
  {
    name: 'suspicious',
    label: 'Flagged transactions',
    text: 'Records the checks marked for review, with the reasons. A flag is not a finding.',
  },
]

export const INVOICE_STATUSES = [
  { value: 'unpaid', label: 'Unpaid' },
  { value: 'partial', label: 'Partly paid' },
  { value: 'paid', label: 'Paid' },
  { value: 'cancelled', label: 'Cancelled' },
]
export const CASE_STATUSES = [
  { value: 'open', label: 'Open' },
  { value: 'in_review', label: 'In review' },
  { value: 'resolved', label: 'Resolved' },
  { value: 'false_alarm', label: 'False alarm' },
]

export interface ReportQuery {
  date_from?: string
  date_to?: string
  party_id?: number
  status?: string
  overdue?: 'true' | 'false'
  level?: string
  type?: string
}

export const getReport = (name: ReportName, query: ReportQuery, page: number, pageSize: number) =>
  apiGet<Report>(`/reports/${name}`, { ...query, page, page_size: pageSize })

/** Saves the whole report under the server's file name; the request carries the sign-in token. */
export const downloadReport = (name: ReportName, query: ReportQuery, format: 'csv' | 'xlsx') =>
  apiDownload(`/reports/${name}/export`, { ...query, format })
