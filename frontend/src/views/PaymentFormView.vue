<script setup lang="ts">
import AppIcon from '../components/AppIcon.vue'
import { computed, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import ErrorNote from '../components/ErrorNote.vue'
import { ApiError } from '../api/client'
import {
  createPayment,
  listInvoices,
  type Direction,
  type InvoiceSummary,
  type Method,
} from '../api/finance'
import PartyPicker from '../components/PartyPicker.vue'
import { day, isoToday, money } from '../format'
import { toast } from '../ui/feedback'
import { keepWarnings } from '../ui/invoices'

const route = useRoute()
const router = useRouter()

const direction = ref<Direction>(route.query.direction === 'out' ? 'out' : 'in')
const partyId = ref<number | null>(route.query.party_id ? Number(route.query.party_id) : null)
const preselected = route.query.invoice_id ? Number(route.query.invoice_id) : null
const form = reactive({
  payment_date: isoToday(),
  amount: '',
  method: 'bank' as Method,
  external_reference: '',
})

const openInvoices = ref<InvoiceSummary[]>([])
/** invoice id -> amount to apply, as typed */
const applied = ref<Record<number, string>>({})
const loadingInvoices = ref(false)
const invoicesError = ref<string | null>(null)

// whole paise, so adding amounts never drifts
const toPaise = (value: string | number) => Math.round(Number(value || 0) * 100)
const fromPaise = (paise: number) => (paise / 100).toFixed(2)

async function loadOpenInvoices() {
  openInvoices.value = []
  applied.value = {}
  if (partyId.value === null) return
  loadingInvoices.value = true
  invoicesError.value = null
  try {
    const page = await listInvoices({
      type: direction.value === 'in' ? 'sales' : 'purchase',
      party_id: partyId.value,
      status: ['unpaid', 'partial'],
      sort: 'invoice_date',
      page_size: 100,
    })
    openInvoices.value = page.items
    const chosen = page.items.find((invoice) => invoice.id === preselected)
    if (chosen) {
      applied.value = { [chosen.id]: chosen.balance }
      if (!form.amount) form.amount = chosen.balance
    }
  } catch (e) {
    invoicesError.value = e instanceof ApiError ? e.message : 'Could not load open invoices'
  } finally {
    loadingInvoices.value = false
  }
}
watch(partyId, loadOpenInvoices, { immediate: true })

function chooseDirection(choice: Direction) {
  if (choice === direction.value) return
  direction.value = choice
  partyId.value = null
}

/** Spread the payment over the open invoices, oldest first. */
function fillOldestFirst() {
  let left = toPaise(form.amount)
  const next: Record<number, string> = {}
  for (const invoice of openInvoices.value) {
    if (left <= 0) break
    const take = Math.min(left, toPaise(invoice.balance))
    next[invoice.id] = fromPaise(take)
    left -= take
  }
  applied.value = next
}

const allocatedPaise = computed(() =>
  Object.values(applied.value).reduce((sum, value) => sum + toPaise(value), 0),
)
const unallocatedPaise = computed(() => toPaise(form.amount) - allocatedPaise.value)
const overBalance = computed(() =>
  openInvoices.value.filter(
    (invoice) => toPaise(applied.value[invoice.id] ?? 0) > toPaise(invoice.balance),
  ),
)
const problem = computed(() => {
  if (unallocatedPaise.value < 0) return 'The amounts applied add up to more than the payment.'
  if (overBalance.value.length)
    return `More than the balance is applied to ${overBalance.value.map((i) => i.ref_code).join(', ')}.`
  return null
})

const error = ref<string | null>(null)
const busy = ref(false)

async function submit() {
  if (partyId.value === null) {
    error.value = `Choose a ${direction.value === 'in' ? 'customer' : 'supplier'}.`
    return
  }
  if (problem.value) {
    error.value = problem.value
    return
  }
  busy.value = true
  error.value = null
  try {
    const saved = await createPayment({
      direction: direction.value,
      party_id: partyId.value,
      payment_date: form.payment_date,
      amount: fromPaise(toPaise(form.amount)),
      method: form.method,
      external_reference: form.external_reference.trim() || null,
      allocations: Object.entries(applied.value)
        .filter(([, amount]) => toPaise(amount) > 0)
        .map(([id, amount]) => ({ invoice_id: Number(id), amount: fromPaise(toPaise(amount)) })),
    })
    keepWarnings(saved.warnings)
    toast(`${saved.payment.ref_code} is saved.`)
    await router.push(`/payments/${saved.payment.id}`)
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not save the payment'
  } finally {
    busy.value = false
  }
}

const methods: { value: Method; label: string }[] = [
  { value: 'bank', label: 'Bank transfer' },
  { value: 'upi', label: 'UPI' },
  { value: 'cheque', label: 'Cheque' },
  { value: 'card', label: 'Card' },
  { value: 'cash', label: 'Cash' },
]
</script>

<template>
  <section class="mx-auto max-w-5xl space-y-5">
    <RouterLink to="/payments" class="back-link"><AppIcon name="back" :size="16" /> Payments</RouterLink>

    <h1 class="page-title">
      {{ direction === 'in' ? 'Record money received' : 'Record money paid' }}
    </h1>

    <form class="card space-y-6 p-6" @submit.prevent="submit">
      <div class="grid gap-4 sm:grid-cols-2">
        <div class="field sm:col-span-2">
          <span class="field-label">Direction</span>
          <div class="segmented self-start" role="group" aria-label="Direction">
            <button type="button" :aria-pressed="direction === 'in'" @click="chooseDirection('in')">
              Received
            </button>
            <button type="button" :aria-pressed="direction === 'out'" @click="chooseDirection('out')">
              Paid
            </button>
          </div>
        </div>
        <div class="field sm:col-span-2">
          <span class="field-label">{{ direction === 'in' ? 'Customer' : 'Supplier' }}</span>
          <PartyPicker v-model="partyId" :type="direction === 'in' ? 'customer' : 'supplier'" />
        </div>
        <label class="field">
          <span class="field-label">Date</span>
          <input v-model="form.payment_date" type="date" required class="input" />
        </label>
        <label class="field">
          <span class="field-label">Amount (₹)</span>
          <input
            v-model="form.amount"
            type="number"
            min="0.01"
            step="0.01"
            required
            placeholder="0.00"
            class="input"
          />
        </label>
        <label class="field">
          <span class="field-label">Method</span>
          <select v-model="form.method" class="input">
            <option v-for="m in methods" :key="m.value" :value="m.value">{{ m.label }}</option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">
            Reference <span class="optional">(optional)</span>
          </span>
          <input
            v-model="form.external_reference"
            maxlength="64"
            placeholder="UTR, UPI or cheque number"
            class="input"
          />
        </label>
      </div>

      <div v-if="partyId !== null">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h2 class="card-title">Apply to open invoices</h2>
          <button
            v-if="openInvoices.length"
            type="button"
            :disabled="!form.amount"
            class="btn btn-ghost !text-link"
            @click="fillOldestFirst"
          >
            Fill oldest first
          </button>
        </div>
        <ErrorNote v-if="invoicesError" :text="invoicesError" />
        <p v-else-if="loadingInvoices" class="mt-2 text-muted">Loading…</p>
        <p v-else-if="openInvoices.length === 0" class="mt-2 text-muted">
          This party has no open invoices. The payment will be saved as unallocated.
        </p>
        <div v-else class="table-wrap mt-3"><table class="table table-flush">
          <thead>
            <tr>
              <th>Invoice</th>
              <th>Date</th>
              <th>Due</th>
              <th class="num">Balance</th>
              <th class="w-40">Apply (₹)</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="invoice in openInvoices" :key="invoice.id">
              <td>
                <span class="ref">{{ invoice.ref_code }}</span>
                <span class="block text-xs text-muted">{{ invoice.invoice_number }}</span>
              </td>
              <td>{{ day(invoice.invoice_date) }}</td>
              <td :class="invoice.is_overdue ? 'text-danger-text' : ''">
                {{ day(invoice.due_date) }}
              </td>
              <td class="num">{{ money(invoice.balance) }}</td>
              <td>
                <input
                  v-model="applied[invoice.id]"
                  type="number"
                  min="0"
                  step="0.01"
                  :max="invoice.balance"
                  :aria-label="`Amount to apply to ${invoice.ref_code}`"
                  class="input"
                />
              </td>
            </tr>
          </tbody>
        </table></div>
        <p class="mt-3 text-right tabular-nums text-ink2">
          Applied {{ money(fromPaise(allocatedPaise)) }} · Unallocated
          {{ money(fromPaise(Math.max(0, unallocatedPaise))) }}
        </p>
        <p v-if="problem" class="notice notice-warn mt-2">{{ problem }}</p>
      </div>

      <ErrorNote v-if="error" :text="error" />

      <div class="flex justify-end gap-2">
        <RouterLink to="/payments" class="btn btn-secondary">Cancel</RouterLink>
        <button type="submit" :disabled="busy" class="btn btn-primary">
          {{ busy ? 'Saving…' : 'Save payment' }}
        </button>
      </div>
    </form>
  </section>
</template>
