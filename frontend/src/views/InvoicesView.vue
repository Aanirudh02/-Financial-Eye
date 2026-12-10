<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter, type LocationQueryRaw } from 'vue-router'
import { ApiError, type Page } from '../api/client'
import {
  listInvoices,
  type InvoiceStatus,
  type InvoiceSummary,
  type InvoiceType,
} from '../api/finance'
import InvoiceStatusBadge from '../components/InvoiceStatusBadge.vue'
import PagerBar from '../components/PagerBar.vue'
import { day, money } from '../format'
import { useAuthStore } from '../stores/auth'

const PAGE_SIZE = 25

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

/** The filters live in the address, so a dashboard figure can link to a filtered list. */
function text(name: string): string {
  const value = route.query[name]
  return typeof value === 'string' ? value : ''
}

const filters = computed(() => ({
  type: (text('type') || undefined) as InvoiceType | undefined,
  status: text('status') || undefined,
  overdue: text('overdue') === 'true' ? true : undefined,
  party_id: text('party_id') ? Number(text('party_id')) : undefined,
  q: text('q') || undefined,
  date_from: text('date_from') || undefined,
  date_to: text('date_to') || undefined,
  sort: text('sort') || undefined,
  page: Number(text('page')) || 1,
}))

function setFilter(changes: LocationQueryRaw) {
  const query: LocationQueryRaw = { ...route.query, ...changes }
  if (!('page' in changes)) delete query.page // a new filter starts on page 1
  for (const key of Object.keys(query)) if (query[key] === '' || query[key] == null) delete query[key]
  router.replace({ query })
}

const search = ref(text('q'))
let searchTimer: ReturnType<typeof setTimeout> | undefined
watch(search, (value) => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => setFilter({ q: value.trim() }), 300)
})

const result = ref<Page<InvoiceSummary> | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)

let requestId = 0
async function load() {
  const id = ++requestId
  loading.value = true
  error.value = null
  try {
    const { status, ...rest } = filters.value
    // 'open' is shorthand for unpaid or part paid (what receivables and payables count)
    const statuses: InvoiceStatus[] | undefined =
      status === 'open' ? ['unpaid', 'partial'] : status ? [status as InvoiceStatus] : undefined
    const data = await listInvoices({ ...rest, status: statuses, page_size: PAGE_SIZE })
    if (id === requestId) result.value = data
  } catch (e) {
    if (id === requestId) error.value = e instanceof ApiError ? e.message : 'Could not load invoices'
  } finally {
    if (id === requestId) loading.value = false
  }
}
watch(filters, load, { immediate: true, deep: true })

const page = computed({
  get: () => filters.value.page,
  set: (value: number) => setFilter({ page: String(value) }),
})

const title = computed(() =>
  filters.value.type === 'sales'
    ? 'Sales invoices'
    : filters.value.type === 'purchase'
      ? 'Purchase invoices'
      : 'Invoices',
)

const typeTabs: { label: string; value: string }[] = [
  { label: 'All', value: '' },
  { label: 'Sales', value: 'sales' },
  { label: 'Purchases', value: 'purchase' },
]
const statuses: { label: string; value: string }[] = [
  { label: 'Any status', value: '' },
  { label: 'Open (unpaid or part paid)', value: 'open' },
  { label: 'Unpaid', value: 'unpaid' },
  { label: 'Part paid', value: 'partial' },
  { label: 'Paid', value: 'paid' },
  { label: 'Cancelled', value: 'cancelled' },
]
const sorts: { label: string; value: string }[] = [
  { label: 'Newest first', value: '' },
  { label: 'Oldest first', value: 'invoice_date' },
  { label: 'Due soonest', value: 'due_date' },
  { label: 'Largest total', value: '-total' },
  { label: 'Largest balance', value: '-balance' },
]

const hasFilters = computed(() =>
  Object.keys(route.query).some((key) => !['page', 'sort', 'type'].includes(key)),
)

const control =
  'rounded border border-slate-300 bg-white px-3 py-1.5 text-sm focus:border-slate-500 focus:outline-none'
</script>

<template>
  <section class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h2 class="text-lg font-medium">{{ title }}</h2>
      <div v-if="auth.canWrite" class="flex gap-2">
        <RouterLink
          :to="{ name: 'invoice-new', query: { type: 'sales' } }"
          class="rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700"
        >
          New sales invoice
        </RouterLink>
        <RouterLink
          :to="{ name: 'invoice-new', query: { type: 'purchase' } }"
          class="rounded border border-slate-300 bg-white px-4 py-2 text-sm font-medium hover:bg-slate-50"
        >
          New purchase invoice
        </RouterLink>
      </div>
    </div>

    <div class="flex flex-wrap items-center gap-3">
      <div class="flex rounded border border-slate-300 bg-white text-sm" role="tablist">
        <button
          v-for="tab in typeTabs"
          :key="tab.label"
          role="tab"
          :aria-selected="(filters.type ?? '') === tab.value"
          class="px-3 py-1.5 first:rounded-l last:rounded-r"
          :class="(filters.type ?? '') === tab.value ? 'bg-slate-900 text-white' : 'hover:bg-slate-50'"
          @click="setFilter({ type: tab.value })"
        >
          {{ tab.label }}
        </button>
      </div>
      <select
        :value="filters.status ?? ''"
        aria-label="Status"
        :class="control"
        @change="setFilter({ status: ($event.target as HTMLSelectElement).value })"
      >
        <option v-for="s in statuses" :key="s.value" :value="s.value">{{ s.label }}</option>
      </select>
      <label class="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          :checked="filters.overdue === true"
          @change="setFilter({ overdue: ($event.target as HTMLInputElement).checked ? 'true' : '' })"
        />
        Overdue only
      </label>
      <input
        v-model="search"
        type="search"
        placeholder="Invoice number or SI-/PI- code"
        aria-label="Search invoice number or reference"
        class="w-64"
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
      <select
        :value="filters.sort ?? ''"
        aria-label="Sort"
        :class="control"
        @change="setFilter({ sort: ($event.target as HTMLSelectElement).value })"
      >
        <option v-for="s in sorts" :key="s.value" :value="s.value">{{ s.label }}</option>
      </select>
      <button
        v-if="hasFilters"
        class="text-sm text-slate-700 underline"
        @click="((search = ''), router.replace({ query: filters.type ? { type: filters.type } : {} }))"
      >
        Clear filters
      </button>
    </div>
    <p v-if="filters.party_id" class="text-sm text-slate-600">
      Showing one party's invoices.
      <RouterLink :to="`/parties/${filters.party_id}`" class="underline">Open the party</RouterLink>
    </p>

    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <div class="overflow-x-auto rounded-lg border border-slate-200 bg-white">
      <table class="w-full text-left text-sm">
        <thead class="border-b border-slate-200 bg-slate-50 text-slate-600">
          <tr>
            <th class="px-4 py-2 font-medium">Reference</th>
            <th class="px-4 py-2 font-medium">Number</th>
            <th class="px-4 py-2 font-medium">Party</th>
            <th class="px-4 py-2 font-medium">Date</th>
            <th class="px-4 py-2 font-medium">Due</th>
            <th class="px-4 py-2 text-right font-medium">Total</th>
            <th class="px-4 py-2 text-right font-medium">Balance</th>
            <th class="px-4 py-2 font-medium">Status</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="invoice in result?.items ?? []"
            :key="invoice.id"
            class="border-b border-slate-100 last:border-0 hover:bg-slate-50"
          >
            <td class="px-4 py-2 font-mono">
              <RouterLink :to="`/invoices/${invoice.id}`" class="underline">
                {{ invoice.ref_code }}
              </RouterLink>
            </td>
            <td class="px-4 py-2">{{ invoice.invoice_number }}</td>
            <td class="px-4 py-2">
              <RouterLink :to="`/parties/${invoice.party.id}`" class="hover:underline">
                {{ invoice.party.name }}
              </RouterLink>
            </td>
            <td class="px-4 py-2 whitespace-nowrap">{{ day(invoice.invoice_date) }}</td>
            <td class="px-4 py-2 whitespace-nowrap">
              {{ day(invoice.due_date) }}
              <span v-if="invoice.is_overdue" class="block text-xs text-red-700">
                {{ invoice.days_overdue }} days late
              </span>
            </td>
            <td class="px-4 py-2 text-right tabular-nums">{{ money(invoice.total) }}</td>
            <td class="px-4 py-2 text-right tabular-nums">{{ money(invoice.balance) }}</td>
            <td class="px-4 py-2">
              <InvoiceStatusBadge :status="invoice.status" :overdue="invoice.is_overdue" />
            </td>
          </tr>
          <tr v-if="result && result.items.length === 0">
            <td colspan="8" class="px-4 py-8 text-center text-slate-500">No invoices match.</td>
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
      :noun="['invoice', 'invoices']"
    />
  </section>
</template>
