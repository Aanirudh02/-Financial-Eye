<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ApiError } from '../api/client'
import {
  createInvoice,
  getInvoice,
  replaceInvoice,
  type Invoice,
  type InvoiceLineInput,
  type InvoiceType,
} from '../api/finance'
import PartyPicker from '../components/PartyPicker.vue'
import { addDays, isoToday, money } from '../format'

const route = useRoute()
const router = useRouter()

const editingId = route.params.id ? Number(route.params.id) : null
const existing = ref<Invoice | null>(null)
const loadError = ref<string | null>(null)

const invoiceType = ref<InvoiceType>(route.query.type === 'purchase' ? 'purchase' : 'sales')
const partyId = ref<number | null>(route.query.party_id ? Number(route.query.party_id) : null)
// switching between sales and purchase on a new invoice clears the party (customer vs supplier)
const typeChosenByUser = (choice: InvoiceType) => {
  invoiceType.value = choice
  partyId.value = null
}
const today = isoToday()
const form = reactive({
  invoice_number: '',
  invoice_date: today,
  due_date: addDays(today, 30),
  tax_pct: '18',
})
const blankLine = (): InvoiceLineInput => ({
  description: '',
  quantity: '1',
  unit_price: '',
  discount_pct: '0',
})
const lines = ref<InvoiceLineInput[]>([blankLine()])

onMounted(async () => {
  if (editingId === null) return
  try {
    const invoice = await getInvoice(editingId)
    existing.value = invoice
    invoiceType.value = invoice.invoice_type
    partyId.value = invoice.party.id
    Object.assign(form, {
      invoice_number: invoice.invoice_number,
      invoice_date: invoice.invoice_date,
      due_date: invoice.due_date,
      tax_pct: String(Number(invoice.tax_pct)),
    })
    lines.value = invoice.items.map((item) => ({
      description: item.description,
      quantity: String(Number(item.quantity)),
      unit_price: item.unit_price,
      discount_pct: String(Number(item.discount_pct)),
    }))
  } catch (e) {
    loadError.value = e instanceof ApiError ? e.message : 'Could not load the invoice'
  }
})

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

const paid = computed(() => Number(existing.value?.amount_paid ?? 0))
const partyLocked = computed(() => paid.value > 0)

const error = ref<string | null>(null)
const busy = ref(false)

async function submit() {
  if (partyId.value === null) {
    error.value = `Choose a ${invoiceType.value === 'sales' ? 'customer' : 'supplier'}.`
    return
  }
  busy.value = true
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
    const saved = editingId
      ? await replaceInvoice(editingId, body)
      : await createInvoice({ ...body, invoice_type: invoiceType.value })
    // the detail page shows any duplicate warnings once
    sessionStorage.setItem('financial-eye.warnings', JSON.stringify(saved.warnings))
    await router.push(`/invoices/${saved.invoice.id}`)
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not save the invoice'
  } finally {
    busy.value = false
  }
}

const input =
  'mt-1 w-full rounded border border-slate-300 px-3 py-2 focus:border-slate-500 focus:outline-none disabled:bg-slate-100 disabled:text-slate-500'
const cell = 'w-full rounded border border-slate-300 px-2 py-1.5 focus:border-slate-500 focus:outline-none'
</script>

<template>
  <section class="space-y-4">
    <RouterLink
      :to="editingId ? `/invoices/${editingId}` : '/invoices'"
      class="text-sm text-slate-600 underline"
    >
      ← Back
    </RouterLink>
    <p v-if="loadError" role="alert" class="text-sm text-red-700">{{ loadError }}</p>

    <form
      v-else
      class="space-y-6 rounded-lg border border-slate-200 bg-white p-6"
      @submit.prevent="submit"
    >
      <h2 class="text-lg font-medium">
        <template v-if="existing">Edit {{ existing.ref_code }}</template>
        <template v-else>New {{ invoiceType === 'sales' ? 'sales' : 'purchase' }} invoice</template>
      </h2>

      <div class="grid gap-4 sm:grid-cols-2">
        <fieldset v-if="!editingId" class="text-sm sm:col-span-2">
          <legend class="text-slate-700">Type</legend>
          <div class="mt-1 flex gap-4">
            <label class="flex items-center gap-2">
              <input
                type="radio"
                :checked="invoiceType === 'sales'"
                @change="typeChosenByUser('sales')"
              />
              Sales (to a customer)
            </label>
            <label class="flex items-center gap-2">
              <input
                type="radio"
                :checked="invoiceType === 'purchase'"
                @change="typeChosenByUser('purchase')"
              />
              Purchase (from a supplier)
            </label>
          </div>
        </fieldset>
        <div class="text-sm sm:col-span-2">
          <span class="text-slate-700">{{ invoiceType === 'sales' ? 'Customer' : 'Supplier' }}</span>
          <PartyPicker
            v-model="partyId"
            :type="invoiceType === 'sales' ? 'customer' : 'supplier'"
            :disabled="partyLocked"
          />
          <p v-if="partyLocked" class="mt-1 text-xs text-slate-500">
            The party cannot change because payments are already allocated to this invoice.
          </p>
        </div>
        <label class="block text-sm">
          <span class="text-slate-700">Invoice number</span>
          <input v-model="form.invoice_number" required maxlength="64" :class="input" />
        </label>
        <label class="block text-sm">
          <span class="text-slate-700">Tax rate (%)</span>
          <input
            v-model="form.tax_pct"
            type="number"
            min="0"
            max="100"
            step="0.01"
            required
            :class="input"
          />
        </label>
        <label class="block text-sm">
          <span class="text-slate-700">Invoice date</span>
          <input v-model="form.invoice_date" type="date" required :class="input" />
        </label>
        <label class="block text-sm">
          <span class="text-slate-700">Due date</span>
          <input
            v-model="form.due_date"
            type="date"
            required
            :min="form.invoice_date"
            :class="input"
          />
        </label>
      </div>

      <div class="overflow-x-auto">
        <table class="w-full text-left text-sm">
          <thead class="text-slate-600">
            <tr>
              <th class="py-2 pr-2 font-medium">Item</th>
              <th class="w-24 px-2 py-2 font-medium">Quantity</th>
              <th class="w-32 px-2 py-2 font-medium">Unit price</th>
              <th class="w-24 px-2 py-2 font-medium">Discount %</th>
              <th class="w-32 px-2 py-2 text-right font-medium">Line total</th>
              <th class="w-10"><span class="sr-only">Remove</span></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(line, index) in lines" :key="index">
              <td class="py-1 pr-2">
                <input
                  v-model="line.description"
                  required
                  maxlength="200"
                  :aria-label="`Item ${index + 1}`"
                  :class="cell"
                />
              </td>
              <td class="px-2 py-1">
                <input
                  v-model="line.quantity"
                  type="number"
                  min="0.001"
                  step="0.001"
                  required
                  :aria-label="`Quantity ${index + 1}`"
                  :class="cell"
                />
              </td>
              <td class="px-2 py-1">
                <input
                  v-model="line.unit_price"
                  type="number"
                  min="0"
                  step="0.01"
                  required
                  :aria-label="`Unit price ${index + 1}`"
                  :class="cell"
                />
              </td>
              <td class="px-2 py-1">
                <input
                  v-model="line.discount_pct"
                  type="number"
                  min="0"
                  max="100"
                  step="0.01"
                  :aria-label="`Discount ${index + 1}`"
                  :class="cell"
                />
              </td>
              <td class="px-2 py-1 text-right tabular-nums">
                {{ money(preview.lineTotals[index] ?? 0) }}
              </td>
              <td class="py-1 text-right">
                <button
                  type="button"
                  :disabled="lines.length === 1"
                  class="px-2 text-slate-500 hover:text-red-700 disabled:opacity-30"
                  :aria-label="`Remove item ${index + 1}`"
                  @click="lines.splice(index, 1)"
                >
                  ✕
                </button>
              </td>
            </tr>
          </tbody>
        </table>
        <button
          type="button"
          class="mt-2 text-sm text-slate-700 underline"
          @click="lines.push(blankLine())"
        >
          Add item
        </button>
      </div>

      <dl class="ml-auto grid max-w-xs grid-cols-2 gap-1 text-sm tabular-nums">
        <dt class="text-slate-600">Subtotal</dt>
        <dd class="text-right">{{ money(preview.subtotal) }}</dd>
        <dt class="text-slate-600">Discount</dt>
        <dd class="text-right">− {{ money(preview.discount) }}</dd>
        <dt class="text-slate-600">Tax</dt>
        <dd class="text-right">{{ money(preview.tax) }}</dd>
        <dt class="font-medium">Total</dt>
        <dd class="text-right font-medium">{{ money(preview.total) }}</dd>
        <template v-if="paid > 0">
          <dt class="text-slate-600">Already paid</dt>
          <dd class="text-right">{{ money(paid) }}</dd>
        </template>
      </dl>
      <p v-if="paid > preview.total" class="text-sm text-amber-800">
        The total cannot be less than the {{ money(paid) }} already paid.
      </p>

      <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

      <div class="flex gap-3">
        <button
          type="submit"
          :disabled="busy"
          class="rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
        >
          {{ busy ? 'Saving…' : 'Save invoice' }}
        </button>
        <RouterLink
          :to="editingId ? `/invoices/${editingId}` : '/invoices'"
          class="rounded border border-slate-300 px-4 py-2 text-sm hover:bg-slate-50"
        >
          Cancel
        </RouterLink>
      </div>
    </form>
  </section>
</template>
