<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { ApiError } from '../api/client'
import {
  createInvoice,
  replaceInvoice,
  type Invoice,
  type InvoiceLineInput,
  type InvoiceSaved,
  type InvoiceType,
} from '../api/finance'
import { addDays, isoToday, money } from '../format'
import AppIcon from './AppIcon.vue'
import ErrorNote from './ErrorNote.vue'
import PartyPicker from './PartyPicker.vue'

const props = defineProps<{
  /** The invoice to edit; omit to create a new one. */
  invoice?: Invoice
  defaultType?: InvoiceType
  defaultPartyId?: number | null
}>()
const emit = defineEmits<{ saved: [result: InvoiceSaved]; cancel: []; busy: [value: boolean] }>()

const invoiceType = ref<InvoiceType>(props.invoice?.invoice_type ?? props.defaultType ?? 'sales')
const partyId = ref<number | null>(props.invoice?.party.id ?? props.defaultPartyId ?? null)
// switching between sales and purchase on a new invoice clears the party (customer vs supplier)
function chooseType(choice: InvoiceType) {
  if (choice === invoiceType.value) return
  invoiceType.value = choice
  partyId.value = null
}
const today = isoToday()
const form = reactive({
  invoice_number: props.invoice?.invoice_number ?? '',
  invoice_date: props.invoice?.invoice_date ?? today,
  due_date: props.invoice?.due_date ?? addDays(today, 30),
  tax_pct: String(Number(props.invoice?.tax_pct ?? 18)),
})
const blankLine = (): InvoiceLineInput => ({
  description: '',
  quantity: '1',
  unit_price: '',
  discount_pct: '0',
})
const lines = ref<InvoiceLineInput[]>(
  props.invoice?.items.map((item) => ({
    description: item.description,
    quantity: String(Number(item.quantity)),
    unit_price: item.unit_price,
    discount_pct: String(Number(item.discount_pct)),
  })) ?? [blankLine()],
)

// A preview only: the server computes the stored amounts (app/services/invoice_math.py).
const cents = (value: number) => Math.round(value * 100)
const preview = computed(() => {
  let subtotal = 0
  let net = 0
  const lineTotals = lines.value.map((line) => {
    const gross = cents(Number(line.quantity || 0) * Number(line.unit_price || 0))
    const after = Math.round((gross * (100 - Number(line.discount_pct || 0))) / 100)
    subtotal += gross
    net += after
    return after / 100
  })
  const tax = Math.round((net * Number(form.tax_pct || 0)) / 100)
  return {
    lineTotals,
    subtotal: subtotal / 100,
    discount: (subtotal - net) / 100,
    tax: tax / 100,
    total: (net + tax) / 100,
  }
})

const paid = computed(() => Number(props.invoice?.amount_paid ?? 0))

const error = ref<string | null>(null)
const busy = ref(false)

async function submit() {
  if (partyId.value === null) {
    error.value = `Choose a ${invoiceType.value === 'sales' ? 'customer' : 'supplier'}.`
    return
  }
  busy.value = true
  emit('busy', true)
  error.value = null
  // number inputs hand back numbers; the API takes exact decimal strings
  const body = {
    party_id: partyId.value,
    invoice_number: form.invoice_number,
    invoice_date: form.invoice_date,
    due_date: form.due_date,
    tax_pct: String(form.tax_pct || 0),
    items: lines.value.map((line) => ({
      description: line.description,
      quantity: String(line.quantity),
      unit_price: String(line.unit_price),
      discount_pct: String(line.discount_pct || 0),
    })),
  }
  try {
    const saved = props.invoice
      ? await replaceInvoice(props.invoice.id, body)
      : await createInvoice({ ...body, invoice_type: invoiceType.value })
    emit('saved', saved)
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not save the invoice'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}
</script>

<template>
  <form class="space-y-6" @submit.prevent="submit">
    <div class="grid gap-4 sm:grid-cols-2">
      <div v-if="!invoice" class="field sm:col-span-2">
        <span class="field-label">Type</span>
        <div class="segmented self-start" role="group" aria-label="Type">
          <button type="button" :aria-pressed="invoiceType === 'sales'" @click="chooseType('sales')">
            Sale
          </button>
          <button
            type="button"
            :aria-pressed="invoiceType === 'purchase'"
            @click="chooseType('purchase')"
          >
            Purchase
          </button>
        </div>
      </div>
      <div class="field sm:col-span-2">
        <span class="field-label">{{ invoiceType === 'sales' ? 'Customer' : 'Supplier' }}</span>
        <PartyPicker
          v-model="partyId"
          :type="invoiceType === 'sales' ? 'customer' : 'supplier'"
          :disabled="paid > 0"
        />
        <p v-if="paid > 0" class="text-xs text-muted">
          The party cannot change because payments are already allocated to this invoice.
        </p>
      </div>
      <label class="field">
        <span class="field-label">Invoice number</span>
        <input
          v-model="form.invoice_number"
          required
          maxlength="64"
          placeholder="INV-2026-001"
          class="input"
        />
      </label>
      <label class="field">
        <span class="field-label">Tax rate (%)</span>
        <input
          v-model="form.tax_pct"
          type="number"
          min="0"
          max="100"
          step="0.01"
          required
          class="input"
        />
      </label>
      <label class="field">
        <span class="field-label">Invoice date</span>
        <input v-model="form.invoice_date" type="date" required class="input" />
      </label>
      <label class="field">
        <span class="field-label">Due date</span>
        <input v-model="form.due_date" type="date" required :min="form.invoice_date" class="input" />
      </label>
    </div>

    <div>
      <div class="table-wrap">
        <table class="table table-flush min-w-[47rem]">
          <thead>
            <tr>
              <th>Item</th>
              <th class="w-28 !px-2">Quantity</th>
              <th class="w-36 !px-2">Unit price (₹)</th>
              <th class="w-28 !px-2">Discount (%)</th>
              <th class="num w-36">Line total</th>
              <th class="w-10"><span class="sr-only">Remove</span></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(line, index) in lines" :key="index">
              <td class="!py-2 !pr-2">
                <input
                  v-model="line.description"
                  required
                  maxlength="200"
                  placeholder="Copper wire 2.5 mm"
                  :aria-label="`Item ${index + 1}`"
                  class="input"
                />
              </td>
              <td class="!px-2 !py-2">
                <input
                  v-model="line.quantity"
                  type="number"
                  min="0.001"
                  step="0.001"
                  required
                  :aria-label="`Quantity ${index + 1}`"
                  class="input"
                />
              </td>
              <td class="!px-2 !py-2">
                <input
                  v-model="line.unit_price"
                  type="number"
                  min="0"
                  step="0.01"
                  required
                  placeholder="0.00"
                  :aria-label="`Unit price ${index + 1}`"
                  class="input"
                />
              </td>
              <td class="!px-2 !py-2">
                <input
                  v-model="line.discount_pct"
                  type="number"
                  min="0"
                  max="100"
                  step="0.01"
                  :aria-label="`Discount ${index + 1}`"
                  class="input"
                />
              </td>
              <td class="num">{{ money(preview.lineTotals[index] ?? 0) }}</td>
              <td class="actions">
                <button
                  type="button"
                  :disabled="lines.length === 1"
                  class="btn-icon btn-icon-danger"
                  :aria-label="`Remove item ${index + 1}`"
                  title="Remove the item"
                  @click="lines.splice(index, 1)"
                >
                  <AppIcon name="close" :size="16" />
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <button type="button" class="btn btn-ghost mt-2 -ml-3 !text-link" @click="lines.push(blankLine())">
        <AppIcon name="plus" :size="16" /> Add item
      </button>
    </div>

    <dl
      class="ml-auto grid w-full max-w-xs grid-cols-2 items-baseline gap-y-1.5 rounded-xl bg-subtle px-4 py-3 tabular-nums"
    >
      <dt class="text-muted">Subtotal</dt>
      <dd class="text-right">{{ money(preview.subtotal) }}</dd>
      <dt class="text-muted">Discount</dt>
      <dd class="text-right">− {{ money(preview.discount) }}</dd>
      <dt class="text-muted">Tax</dt>
      <dd class="text-right">{{ money(preview.tax) }}</dd>
      <dt class="text-base font-semibold">Total</dt>
      <dd class="text-right text-base font-semibold">{{ money(preview.total) }}</dd>
      <template v-if="paid > 0">
        <dt class="text-muted">Already paid</dt>
        <dd class="text-right">{{ money(paid) }}</dd>
      </template>
    </dl>
    <p v-if="paid > preview.total" class="notice notice-warn">
      The total cannot be less than the {{ money(paid) }} already paid.
    </p>
    <ErrorNote v-if="error" :text="error" />

    <div class="flex justify-end gap-2">
      <button type="button" class="btn btn-secondary" :disabled="busy" @click="emit('cancel')">
        Cancel
      </button>
      <button type="submit" :disabled="busy" class="btn btn-primary">
        {{ busy ? 'Saving…' : invoice ? 'Save changes' : 'Save invoice' }}
      </button>
    </div>
  </form>
</template>
