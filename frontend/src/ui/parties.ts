import { deleteParty } from '../api/parties'
import { askConfirm, toast } from './feedback'

/** The server refuses if the party has any invoice or payment; the dialog then says so. */
export function confirmDeleteParty(
  party: { id: number; code: string; name: string },
  done: () => unknown,
) {
  askConfirm({
    title: `Delete ${party.name}?`,
    text: `${party.code} is removed for good. Only a party without invoices and payments can be deleted.`,
    action: 'Delete party',
    fallback: 'Could not delete the party',
    run: async () => {
      await deleteParty(party.id)
      toast(`${party.code} is deleted.`)
      await done()
    },
  })
}
