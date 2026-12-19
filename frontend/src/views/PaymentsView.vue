<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter, type LocationQueryRaw } from 'vue-router'
import { ApiError, type Page } from '../api/client'
import { listPayments, METHOD_NAMES, type Direction, type Method, type PaymentSummary } from '../api/finance'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import ErrorNote from '../components/ErrorNote.vue'
import PaginationBar from '../components/PaginationBar.vue'
import SearchInput from '../components/SearchInput.vue'
import SkeletonRows from '../components/SkeletonRows.vue'
import { day, money } from '../format'
import { useAuthStore } from '../stores/auth'

const PAGE_SIZES = [10, 25, 50, 100]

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
  page_size: PAGE_SIZES.includes(Number(text('page_size'))) ? Number(text('page_size')) : 25,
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
    const data = await listPayments({ ...filters.value })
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

const pageSize = computed({
  get: () => filters.value.page_size,
  set: (value: number) => setFilter({ page_size: value === 25 ? '' : String(value) }),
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

const hasFilters = computed(() =>
  Object.keys(route.query).some((key) => !['page', 'page_size', 'direction'].includes(key)),
)
function clearFilters() {
  search.value = ''
  clearTimeout(searchTimer)
  router.replace({ query: filters.value.direction ? { direction: filters.value.direction } : {} })
}
</script>

<template>
  <section class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h1 class="page-title">Payments</h1>
      <div v-if="auth.canWrite" class="flex flex-wrap gap-2">
        <RouterLink :to="{ name: 'payment-new', query: { direction: 'out' } }" class="btn btn-secondary">
          <AppIcon name="moneyOut" :size="16" /> Record money paid
        </RouterLink>
        <RouterLink :to="{ name: 'payment-new', query: { direction: 'in' } }" class="btn btn-primary">
          <AppIcon name="moneyIn" :size="16" /> Record money received
        </RouterLink>
      </div>
    </div>

    <ErrorNote v-if="error" :text="error" />

    <div class="card">
      <div class="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line px-5 py-4">
        <div class="segmented" role="tablist" aria-label="Direction">
          <button
            v-for="tab in tabs"
            :key="tab.label"
            role="tab"
            :aria-selected="(filters.direction ?? '') === tab.value"
            @click="setFilter({ direction: tab.value })"
          >
            {{ tab.label }}
          </button>
        </div>
        <SearchInput
          v-model="search"
          class="min-w-56 flex-1"
          placeholder="Bank or UPI reference, PM- code"
          label="Search reference"
        />
        <select
          :value="filters.method ?? ''"
          aria-label="Method"
          class="input input-auto"
          @change="setFilter({ method: ($event.target as HTMLSelectElement).value })"
        >
          <option v-for="m in methods" :key="m.value" :value="m.value">{{ m.label }}</option>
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
            :checked="filters.unallocated === true"
            @change="
              setFilter({ unallocated: ($event.target as HTMLInputElement).checked ? 'true' : '' })
            "
          />
          Unallocated only
        </label>
        <button v-if="hasFilters" class="btn btn-ghost" @click="clearFilters">
          <AppIcon name="close" :size="16" /> Clear filters
        </button>
      </div>
      <p v-if="filters.party_id" class="border-b border-line bg-subtle px-5 py-2 text-ink2">
        Showing one party's payments.
        <RouterLink :to="`/parties/${filters.party_id}`" class="link">Open the party</RouterLink>
      </p>

      <div class="table-wrap">
        <table class="table table-hover table-wide">
          <thead>
            <tr>
              <th>Payment</th>
              <th>Date</th>
              <th>Party</th>
              <th>Method</th>
              <th>Bank or UPI reference</th>
              <th class="num">Amount</th>
              <th class="num">Unallocated</th>
            </tr>
          </thead>
          <tbody :class="loading && result ? 'opacity-60' : ''">
            <tr v-for="payment in result?.items ?? []" :key="payment.id">
              <td>
                <RouterLink :to="`/payments/${payment.id}`" class="link ref">
                  {{ payment.ref_code }}
                </RouterLink>
                <span class="flex items-center gap-1 text-xs text-muted">
                  <AppIcon :name="payment.direction === 'in' ? 'moneyIn' : 'moneyOut'" :size="13" />
                  {{ payment.direction === 'in' ? 'Received' : 'Paid' }}
                </span>
              </td>
              <td class="whitespace-nowrap">{{ day(payment.payment_date) }}</td>
              <td>
                <RouterLink :to="`/parties/${payment.party.id}`" class="hover:text-link">
                  {{ payment.party.name }}
                </RouterLink>
              </td>
              <td class="whitespace-nowrap">{{ METHOD_NAMES[payment.method] }}</td>
              <td class="ref text-ink2">{{ payment.external_reference ?? '—' }}</td>
              <td class="num font-medium">{{ money(payment.amount) }}</td>
              <td
                class="num"
                :class="Number(payment.unallocated) > 0 ? 'text-warn-text' : 'text-muted'"
              >
                {{ Number(payment.unallocated) > 0 ? money(payment.unallocated) : '—' }}
              </td>
            </tr>
            <SkeletonRows v-if="!result && loading" :columns="7" />
          </tbody>
        </table>
      </div>
      <EmptyState
        v-if="result && result.items.length === 0"
        icon="payment"
        :title="hasFilters ? 'No payments match' : 'No payments yet'"
        :text="hasFilters ? 'Try fewer or different filters.' : 'Record one here, or import a file.'"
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
  </section>
</template>
