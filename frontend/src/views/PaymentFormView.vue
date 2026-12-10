<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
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
    sessionStorage.setItem('financial-eye.warnings', JSON.stringify(saved.warnings))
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

const input =
  'mt-1 w-full rounded border border-slate-300 px-3 py-2 focus:border-slate-500 focus:outline-none'
</script>

<template>
  <section class="space-y-4">
    <RouterLink to="/payments" class="text-sm text-slate-600 underline">← Payments</RouterLink>

    <form class="space-y-6 rounded-lg border border-slate-200 bg-white p-6" @submit.prevent="submit">
      <h2 class="text-lg font-medium">
        {{ direction === 'in' ? 'Record money received' : 'Record money paid' }}
      </h2>

      <div class="grid gap-4 sm:grid-cols-2">
        <fieldset class="text-sm sm:col-span-2">
          <legend class="text-slate-700">Direction</legend>
          <div class="mt-1 flex gap-4">
            <label class="flex items-center gap-2">
              <input type="radio" :checked="direction === 'in'" @change="chooseDirection('in')" />
              Received from a customer
            </label>
            <label class="flex items-center gap-2">
              <input type="radio" :checked="direction === 'out'" @change="chooseDirection('out')" />
              Paid to a supplier
            </label>
          </div>
        </fieldset>
        <div class="text-sm sm:col-span-2">
          <span class="text-slate-700">{{ direction === 'in' ? 'Customer' : 'Supplier' }}</span>
          <PartyPicker v-model="partyId" :type="direction === 'in' ? 'customer' : 'supplier'" />
        </div>
        <label class="block text-sm">
          <span class="text-slate-700">Date</span>
          <input v-model="form.payment_date" type="date" required :class="input" />
        </label>
        <label class="block text-sm">
          <span class="text-slate-700">Amount (₹)</span>
          <input
            v-model="form.amount"
            type="number"
            min="0.01"
            step="0.01"
            required
            :class="input"
          />
        </label>
        <label class="block text-sm">
          <span class="text-slate-700">Method</span>
          <select v-model="form.method" :class="input">
            <option v-for="m in methods" :key="m.value" :value="m.value">{{ m.label }}</option>
          </select>
        </label>
        <label class="block text-sm">
          <span class="text-slate-700">
            Reference <span class="text-slate-400">(UTR, UPI or cheque number)</span>
          </span>
          <input v-model="form.external_reference" maxlength="64" :class="input" />
        </label>
      </div>

      <div v-if="partyId !== null">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="font-medium">Apply to open invoices</h3>
          <button
            v-if="openInvoices.length"
            type="button"
            :disabled="!form.amount"
            class="text-sm text-slate-700 underline disabled:opacity-40"
            @click="fillOldestFirst"
          >
            Fill oldest first
          </button>
        </div>
        <p v-if="invoicesError" role="alert" class="mt-2 text-sm text-red-700">
          {{ invoicesError }}
        </p>
        <p v-else-if="loadingInvoices" class="mt-2 text-sm text-slate-500">Loading…</p>
        <p v-else-if="openInvoices.length === 0" class="mt-2 text-sm text-slate-500">
          This party has no open invoices. The payment will be saved as unallocated.
        </p>
        <table v-else class="mt-2 w-full text-left text-sm">
          <thead class="text-slate-600">
            <tr>
              <th class="py-1 font-medium">Invoice</th>
              <th class="py-1 font-medium">Date</th>
              <th class="py-1 font-medium">Due</th>
              <th class="py-1 text-right font-medium">Balance</th>
              <th class="w-40 py-1 pl-4 font-medium">Apply (₹)</th>
            </tr>
          </thead>
          <tbody class="tabular-nums">
            <tr v-for="invoice in openInvoices" :key="invoice.id">
              <td class="py-1">
                <span class="font-mono">{{ invoice.ref_code }}</span>
                <span class="ml-2 text-slate-500">{{ invoice.invoice_number }}</span>
              </td>
              <td class="py-1">{{ day(invoice.invoice_date) }}</td>
              <td class="py-1" :class="invoice.is_overdue ? 'text-red-700' : ''">
                {{ day(invoice.due_date) }}
              </td>
              <td class="py-1 text-right">{{ money(invoice.balance) }}</td>
              <td class="py-1 pl-4">
                <input
                  v-model="applied[invoice.id]"
                  type="number"
                  min="0"
                  step="0.01"
                  :max="invoice.balance"
                  :aria-label="`Amount to apply to ${invoice.ref_code}`"
                  class="w-full rounded border border-slate-300 px-2 py-1 focus:border-slate-500 focus:outline-none"
                />
              </td>
            </tr>
          </tbody>
        </table>
        <p class="mt-3 text-sm tabular-nums text-slate-700">
          Applied {{ money(fromPaise(allocatedPaise)) }} · Unallocated
          {{ money(fromPaise(Math.max(0, unallocatedPaise))) }}
        </p>
        <p v-if="problem" class="mt-1 text-sm text-amber-800">{{ problem }}</p>
      </div>

      <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

      <div class="flex gap-3">
        <button
          type="submit"
          :disabled="busy"
          class="rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
        >
          {{ busy ? 'Saving…' : 'Save payment' }}
        </button>
        <RouterLink
          to="/payments"
          class="rounded border border-slate-300 px-4 py-2 text-sm hover:bg-slate-50"
        >
          Cancel
        </RouterLink>
      </div>
    </form>
  </section>
</template>
