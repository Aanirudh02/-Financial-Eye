import { cancelInvoice, type DuplicateWarning, type InvoiceSummary } from '../api/finance'
import { askConfirm, toast } from './feedback'

/** An invoice is never deleted: cancelling keeps it on record but counts it nowhere.
 * One with payments allocated cannot be cancelled. */
export const canCancel = (invoice: InvoiceSummary) =>
  invoice.status === 'unpaid' && Number(invoice.amount_paid) === 0

export function confirmCancel(invoice: InvoiceSummary, done: () => unknown) {
  askConfirm({
    title: `Cancel ${invoice.ref_code}?`,
    text: `Invoice ${invoice.invoice_number} of ${invoice.party.name} stays on record but no longer counts in any total. This cannot be undone.`,
    action: 'Cancel invoice',
    keep: 'Keep invoice',
    fallback: 'Could not cancel the invoice',
    run: async () => {
      await cancelInvoice(invoice.id)
      toast(`${invoice.ref_code} is cancelled.`)
      await done()
    },
  })
}

// ---------- duplicate warnings travel from the save to the record's page, shown once ----------

const KEY = 'financial-eye.warnings'
export const keepWarnings = (warnings: DuplicateWarning[]) =>
  sessionStorage.setItem(KEY, JSON.stringify(warnings))
export function takeWarnings(): DuplicateWarning[] {
  const warnings = JSON.parse(sessionStorage.getItem(KEY) ?? '[]')
  sessionStorage.removeItem(KEY)
  return warnings
}
