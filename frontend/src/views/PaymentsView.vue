<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter, type LocationQueryRaw } from 'vue-router'
import { ApiError, type Page } from '../api/client'
import { listPayments, type Direction, type Method, type PaymentSummary } from '../api/finance'
import PagerBar from '../components/PagerBar.vue'
import { day, money } from '../format'
import { useAuthStore } from '../stores/auth'

const PAGE_SIZE = 25

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

function text(name: string): string {
  const value = route.query[name]
  return typeof value === 'string' ? value : ''
}

const filters = computed(() => ({
  direction: (text('direction') || undefined) as Direction | undefined,
  method: (text('method') || undefined) as Method | undefined,
  unallocated: text('unallocated') === 'true' ? true : undefined,
  party_id: text('party_id') ? Number(text('party_id')) : undefined,
  q: text('q') || undefined,
  date_from: text('date_from') || undefined,
  date_to: text('date_to') || undefined,
  page: Number(text('page')) || 1,
}))

function setFilter(changes: LocationQueryRaw) {
  const query: LocationQueryRaw = { ...route.query, ...changes }
  if (!('page' in changes)) delete query.page
  for (const key of Object.keys(query)) if (query[key] === '' || query[key] == null) delete query[key]
  router.replace({ query })
}

const search = ref(text('q'))
let searchTimer: ReturnType<typeof setTimeout> | undefined
watch(search, (value) => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => setFilter({ q: value.trim() }), 300)
})

const result = ref<Page<PaymentSummary> | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)

let requestId = 0
async function load() {
  const id = ++requestId
  loading.value = true
  error.value = null
  try {
    const data = await listPayments({ ...filters.value, page_size: PAGE_SIZE })
    if (id === requestId) result.value = data
  } catch (e) {
    if (id === requestId) error.value = e instanceof ApiError ? e.message : 'Could not load payments'
  } finally {
    if (id === requestId) loading.value = false
  }
}
watch(filters, load, { immediate: true, deep: true })

const page = computed({
  get: () => filters.value.page,
  set: (value: number) => setFilter({ page: String(value) }),
})

const tabs = [
  { label: 'All', value: '' },
  { label: 'Received', value: 'in' },
  { label: 'Paid', value: 'out' },
]
const methods = [
  { label: 'Any method', value: '' },
  { label: 'Bank transfer', value: 'bank' },
  { label: 'UPI', value: 'upi' },
  { label: 'Cheque', value: 'cheque' },
  { label: 'Card', value: 'card' },
  { label: 'Cash', value: 'cash' },
]

const control =
  'rounded border border-slate-300 bg-white px-3 py-1.5 text-sm focus:border-slate-500 focus:outline-none'
</script>

<template>
  <section class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h2 class="text-lg font-medium">Payments</h2>
      <div v-if="auth.canWrite" class="flex gap-2">
        <RouterLink
          :to="{ name: 'payment-new', query: { direction: 'in' } }"
          class="rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700"
        >
          Record money received
        </RouterLink>
        <RouterLink
          :to="{ name: 'payment-new', query: { direction: 'out' } }"
          class="rounded border border-slate-300 bg-white px-4 py-2 text-sm font-medium hover:bg-slate-50"
        >
          Record money paid
        </RouterLink>
      </div>
    </div>

    <div class="flex flex-wrap items-center gap-3">
      <div class="flex rounded border border-slate-300 bg-white text-sm" role="tablist">
        <button
          v-for="tab in tabs"
          :key="tab.label"
          role="tab"
          :aria-selected="(filters.direction ?? '') === tab.value"
          class="px-3 py-1.5 first:rounded-l last:rounded-r"
          :class="
            (filters.direction ?? '') === tab.value ? 'bg-slate-900 text-white' : 'hover:bg-slate-50'
          "
          @click="setFilter({ direction: tab.value })"
        >
          {{ tab.label }}
        </button>
      </div>
      <select
        :value="filters.method ?? ''"
        aria-label="Method"
        :class="control"
        @change="setFilter({ method: ($event.target as HTMLSelectElement).value })"
      >
        <option v-for="m in methods" :key="m.value" :value="m.value">{{ m.label }}</option>
      </select>
      <label class="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          :checked="filters.unallocated === true"
          @change="
            setFilter({ unallocated: ($event.target as HTMLInputElement).checked ? 'true' : '' })
          "
        />
        Unallocated only
      </label>
      <input
        v-model="search"
        type="search"
        placeholder="Reference or PM- code"
        aria-label="Search reference"
        class="w-56"
        :class="control"
      />
      <label class="flex items-center gap-1 text-sm text-slate-600">
        From
        <input
          type="date"
          :value="filters.date_from ?? ''"
          :class="control"
          @change="setFilter({ date_from: ($event.target as HTMLInputElement).value })"
        />
      </label>
      <label class="flex items-center gap-1 text-sm text-slate-600">
        To
        <input
          type="date"
          :value="filters.date_to ?? ''"
          :class="control"
          @change="setFilter({ date_to: ($event.target as HTMLInputElement).value })"
        />
      </label>
    </div>
    <p v-if="filters.party_id" class="text-sm text-slate-600">
      Showing one party's payments.
      <RouterLink :to="`/parties/${filters.party_id}`" class="underline">Open the party</RouterLink>
    </p>

    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <div class="overflow-x-auto rounded-lg border border-slate-200 bg-white">
      <table class="w-full text-left text-sm">
        <thead class="border-b border-slate-200 bg-slate-50 text-slate-600">
          <tr>
            <th class="px-4 py-2 font-medium">Reference</th>
            <th class="px-4 py-2 font-medium">Date</th>
            <th class="px-4 py-2 font-medium">Party</th>
            <th class="px-4 py-2 font-medium">Direction</th>
            <th class="px-4 py-2 font-medium">Method</th>
            <th class="px-4 py-2 font-medium">Bank / UPI ref</th>
            <th class="px-4 py-2 text-right font-medium">Amount</th>
            <th class="px-4 py-2 text-right font-medium">Unallocated</th>
          </tr>
        </thead>
        <tbody class="tabular-nums">
          <tr
            v-for="payment in result?.items ?? []"
            :key="payment.id"
            class="border-b border-slate-100 last:border-0 hover:bg-slate-50"
          >
            <td class="px-4 py-2 font-mono">
              <RouterLink :to="`/payments/${payment.id}`" class="underline">
                {{ payment.ref_code }}
              </RouterLink>
            </td>
            <td class="px-4 py-2 whitespace-nowrap">{{ day(payment.payment_date) }}</td>
            <td class="px-4 py-2">
              <RouterLink :to="`/parties/${payment.party.id}`" class="hover:underline">
                {{ payment.party.name }}
              </RouterLink>
            </td>
            <td class="px-4 py-2">{{ payment.direction === 'in' ? 'Received' : 'Paid' }}</td>
            <td class="px-4 py-2 uppercase">{{ payment.method }}</td>
            <td class="px-4 py-2 font-mono text-xs">{{ payment.external_reference ?? '—' }}</td>
            <td class="px-4 py-2 text-right">{{ money(payment.amount) }}</td>
            <td
              class="px-4 py-2 text-right"
              :class="Number(payment.unallocated) > 0 ? 'text-amber-800' : 'text-slate-400'"
            >
              {{ Number(payment.unallocated) > 0 ? money(payment.unallocated) : '—' }}
            </td>
          </tr>
          <tr v-if="result && result.items.length === 0">
            <td colspan="8" class="px-4 py-8 text-center text-slate-500">No payments match.</td>
          </tr>
          <tr v-if="!result && loading">
            <td colspan="8" class="px-4 py-8 text-center text-slate-500">Loading…</td>
          </tr>
        </tbody>
      </table>
    </div>

    <PagerBar
      v-if="result"
      v-model="page"
      :total="result.total"
      :page-size="PAGE_SIZE"
      :noun="['payment', 'payments']"
    />
  </section>
</template>
