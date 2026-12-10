import { apiDownload, apiGet, apiUpload, type Page } from './client'

export type ImportEntity = 'parties' | 'invoices' | 'payments' | 'bank-transactions'
export type ImportStatus = 'completed' | 'completed_with_errors' | 'failed'

export interface ImportRowError {
  row: number | null
  column: string | null
  message: string
}

export interface ImportSummary {
  id: number
  file_name: string
  entity_type: ImportEntity
  status: ImportStatus
  rows_total: number
  rows_imported: number
  rows_failed: number
  uploaded_by: number
  created_at: string
}

export interface ImportResult extends ImportSummary {
  errors: ImportRowError[]
}

export const ENTITIES: { value: ImportEntity; label: string; hint: string }[] = [
  {
    value: 'parties',
    label: 'Customers and suppliers',
    hint: 'Import these first: other files refer to parties by code.',
  },
  {
    value: 'invoices',
    label: 'Invoices',
    hint: 'One row per line item. Rows of the same invoice must be next to each other. Totals are calculated.',
  },
  {
    value: 'payments',
    label: 'Payments',
    hint: 'Import after invoices. A payment that names an invoice number settles that invoice.',
  },
  {
    value: 'bank-transactions',
    label: 'Bank transactions',
    hint: 'Your bank statement, used later to check payments.',
  },
]

export function uploadImport(entity: ImportEntity, file: File, skipInvalid: boolean) {
  const form = new FormData()
  form.append('file', file)
  form.append('skip_invalid', String(skipInvalid))
  return apiUpload<ImportResult>(`/imports/${entity}`, form)
}

export const getImport = (id: number) => apiGet<ImportResult>(`/imports/${id}`)

export const listImports = (page = 1, pageSize = 10) =>
  apiGet<Page<ImportSummary>>('/imports', { page, page_size: pageSize })

export const downloadTemplate = (entity: ImportEntity, format: 'csv' | 'xlsx') =>
  apiDownload(`/imports/templates/${entity}`, { format })
