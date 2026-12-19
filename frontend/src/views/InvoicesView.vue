<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter, type LocationQueryRaw } from 'vue-router'
import { ApiError, type Page } from '../api/client'
import {
  listInvoices,
  type InvoiceSaved,
  type InvoiceStatus,
  type InvoiceSummary,
  type InvoiceType,
} from '../api/finance'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import ErrorNote from '../components/ErrorNote.vue'
import InvoiceEditDialog from '../components/InvoiceEditDialog.vue'
import InvoiceStatusBadge from '../components/InvoiceStatusBadge.vue'
import PaginationBar from '../components/PaginationBar.vue'
import SearchInput from '../components/SearchInput.vue'
import SkeletonRows from '../components/SkeletonRows.vue'
import { day, money } from '../format'
import { useAuthStore } from '../stores/auth'
import { toast } from '../ui/feedback'
import { canCancel, confirmCancel, keepWarnings } from '../ui/invoices'

const PAGE_SIZES = [10, 25, 50, 100]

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
  page_size: PAGE_SIZES.includes(Number(text('page_size'))) ? Number(text('page_size')) : 25,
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
    const data = await listInvoices({ ...rest, status: statuses })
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

const pageSize = computed({
  get: () => filters.value.page_size,
  set: (value: number) => setFilter({ page_size: value === 25 ? '' : String(value) }),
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
  Object.keys(route.query).some((key) => !['page', 'page_size', 'sort', 'type'].includes(key)),
)

function clearFilters() {
  search.value = ''
  clearTimeout(searchTimer)
  router.replace({ query: filters.value.type ? { type: filters.value.type } : {} })
}

const editing = ref<InvoiceSummary | null>(null)
async function edited({ invoice, warnings }: InvoiceSaved) {
  editing.value = null
  toast(`${invoice.ref_code} is saved.`)
  if (warnings.length === 0) return load()
  keepWarnings(warnings) // they are shown on the invoice's page
  await router.push(`/invoices/${invoice.id}`)
}
const cancelHint = (invoice: InvoiceSummary) =>
  canCancel(invoice)
    ? 'Cancel the invoice'
    : invoice.status === 'cancelled'
      ? 'Already cancelled'
      : 'Payments are allocated, so it cannot be cancelled'
</script>

<template>
  <section class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h1 class="page-title">{{ title }}</h1>
      <div v-if="auth.canWrite" class="flex flex-wrap gap-2">
        <RouterLink :to="{ name: 'invoice-new', query: { type: 'purchase' } }" class="btn btn-secondary">
          <AppIcon name="plus" :size="16" /> Purchase invoice
        </RouterLink>
        <RouterLink :to="{ name: 'invoice-new', query: { type: 'sales' } }" class="btn btn-primary">
          <AppIcon name="plus" :size="16" /> Sales invoice
        </RouterLink>
      </div>
    </div>

    <ErrorNote v-if="error" :text="error" />

    <div class="card">
      <div class="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line px-5 py-4">
        <div class="segmented" role="tablist" aria-label="Type">
          <button
            v-for="tab in typeTabs"
            :key="tab.label"
            role="tab"
            :aria-selected="(filters.type ?? '') === tab.value"
            @click="setFilter({ type: tab.value })"
          >
            {{ tab.label }}
          </button>
        </div>
        <SearchInput
          v-model="search"
          class="min-w-56 flex-1"
          placeholder="Invoice number, SI- or PI- code"
          label="Search invoice number or reference"
        />
        <select
          :value="filters.status ?? ''"
          aria-label="Status"
          class="input input-auto"
          @change="setFilter({ status: ($event.target as HTMLSelectElement).value })"
        >
          <option v-for="s in statuses" :key="s.value" :value="s.value">{{ s.label }}</option>
        </select>
        <select
          :value="filters.sort ?? ''"
          aria-label="Sort"
          class="input input-auto"
          @change="setFilter({ sort: ($event.target as HTMLSelectElement).value })"
        >
          <option v-for="s in sorts" :key="s.value" :value="s.value">{{ s.label }}</option>
        </select>
        <div class="flex items-center gap-2 text-muted">
          <input
            type="date"
            :value="filters.date_from ?? ''"
            aria-label="From date"
            title="From date"
            class="input input-auto"
            @change="setFilter({ date_from: ($event.target as HTMLInputElement).value })"
          />
          to
          <input
            type="date"
            :value="filters.date_to ?? ''"
            aria-label="To date"
            title="To date"
            class="input input-auto"
            @change="setFilter({ date_to: ($event.target as HTMLInputElement).value })"
          />
        </div>
        <label class="flex h-9 items-center gap-2">
          <input
            type="checkbox"
            :checked="filters.overdue === true"
            @change="setFilter({ overdue: ($event.target as HTMLInputElement).checked ? 'true' : '' })"
          />
          Overdue only
        </label>
        <button v-if="hasFilters" class="btn btn-ghost" @click="clearFilters">
          <AppIcon name="close" :size="16" /> Clear filters
        </button>
      </div>
      <p v-if="filters.party_id" class="border-b border-line bg-subtle px-5 py-2 text-ink2">
        Showing one party's invoices.
        <RouterLink :to="`/parties/${filters.party_id}`" class="link">Open the party</RouterLink>
      </p>

      <div class="table-wrap">
        <table class="table table-hover table-wide">
          <thead>
            <tr>
              <th>Invoice</th>
              <th>Party</th>
              <th>Date</th>
              <th>Due</th>
              <th class="num">Total</th>
              <th class="num">Balance</th>
              <th>Status</th>
              <th v-if="auth.canWrite"><span class="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody :class="loading && result ? 'opacity-60' : ''">
            <tr v-for="invoice in result?.items ?? []" :key="invoice.id">
              <td>
                <RouterLink :to="`/invoices/${invoice.id}`" class="link ref">
                  {{ invoice.ref_code }}
                </RouterLink>
                <span class="block text-xs text-muted">{{ invoice.invoice_number }}</span>
              </td>
              <td>
                <RouterLink :to="`/parties/${invoice.party.id}`" class="hover:text-link">
                  {{ invoice.party.name }}
                </RouterLink>
              </td>
              <td class="whitespace-nowrap">{{ day(invoice.invoice_date) }}</td>
              <td class="whitespace-nowrap">
                {{ day(invoice.due_date) }}
                <span v-if="invoice.is_overdue" class="block text-xs text-danger-text">
                  {{ invoice.days_overdue }} {{ invoice.days_overdue === 1 ? 'day' : 'days' }} late
                </span>
              </td>
              <td class="num">{{ money(invoice.total) }}</td>
              <td class="num" :class="Number(invoice.balance) ? 'font-medium' : 'text-muted'">
                {{ money(invoice.balance) }}
              </td>
              <td><InvoiceStatusBadge :status="invoice.status" :overdue="invoice.is_overdue" /></td>
              <td v-if="auth.canWrite" class="actions">
                <button
                  class="btn-icon"
                  :disabled="invoice.status === 'cancelled'"
                  :aria-label="`Edit ${invoice.ref_code}`"
                  :title="invoice.status === 'cancelled' ? 'A cancelled invoice cannot be edited' : 'Edit'"
                  @click="editing = invoice"
                >
                  <AppIcon name="edit" :size="17" />
                </button>
                <button
                  class="btn-icon btn-icon-danger"
                  :disabled="!canCancel(invoice)"
                  :aria-label="`Cancel ${invoice.ref_code}`"
                  :title="cancelHint(invoice)"
                  @click="confirmCancel(invoice, load)"
                >
                  <AppIcon name="ban" :size="17" />
                </button>
              </td>
            </tr>
            <SkeletonRows v-if="!result && loading" :columns="auth.canWrite ? 8 : 7" />
          </tbody>
        </table>
      </div>
      <EmptyState
        v-if="result && result.items.length === 0"
        icon="invoice"
        :title="hasFilters ? 'No invoices match' : 'No invoices yet'"
        :text="hasFilters ? 'Try fewer or different filters.' : 'Add one here, or import a file.'"
      >
        <button v-if="hasFilters" class="btn btn-secondary" @click="clearFilters">Clear filters</button>
      </EmptyState>
      <PaginationBar
        v-if="result && result.total > 0"
        v-model:page="page"
        v-model:page-size="pageSize"
        :total="result.total"
      />
    </div>

    <InvoiceEditDialog
      v-if="editing"
      :invoice-id="editing.id"
      :ref-code="editing.ref_code"
      @saved="edited"
      @close="editing = null"
    />
  </section>
</template>
