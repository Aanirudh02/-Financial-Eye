<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, type RouteLocationRaw } from 'vue-router'
import { ApiError } from '../api/client'
import type { ConsolidatedSummary } from '../api/companies'
import {
  getAgeing,
  getConsolidatedAgeing,
  getConsolidatedMonthly,
  getConsolidatedSummary,
  getMonthly,
  getSummary,
  getTopParties,
  type AgeingRow,
  type DashboardSummary,
  type DateRange,
  type MonthFigures,
  type TopParty,
} from '../api/finance'
import AppIcon from '../components/AppIcon.vue'
import ErrorNote from '../components/ErrorNote.vue'
import PageSkeleton from '../components/PageSkeleton.vue'
import TrendChart from '../components/TrendChart.vue'
import { day, isoToday, money, moneyWhole, month } from '../format'
import { useAuthStore } from '../stores/auth'
import type { IconName } from '../ui/icons'

const auth = useAuthStore()
/** "all": every company the user belongs to, added up (read-only, only with two or more). */
const scope = ref<'company' | 'all'>('company')
const consolidated = computed(() => scope.value === 'all')
const perCompany = ref<ConsolidatedSummary['companies']>([])

type Preset = 'last-12' | 'this-fy' | 'last-fy' | 'all' | 'custom'

/** Indian financial years run 1 April to 31 March. */
function financialYear(offset: number): DateRange {
  const today = isoToday()
  const year = Number(today.slice(0, 4))
  const startYear = (Number(today.slice(5, 7)) >= 4 ? year : year - 1) + offset
  return { date_from: `${startYear}-04-01`, date_to: `${startYear + 1}-03-31` }
}

function lastTwelveMonths(): DateRange {
  const today = isoToday()
  const year = Number(today.slice(0, 4))
  const monthNumber = Number(today.slice(5, 7))
  // from the first day of the month eleven months back, so twelve whole months show
  const start =
    monthNumber === 12
      ? `${year}-01-01`
      : `${year - 1}-${String(monthNumber + 1).padStart(2, '0')}-01`
  return { date_from: start, date_to: today }
}

const preset = ref<Preset>('last-12')
const custom = ref<DateRange>({ date_from: '', date_to: '' })
const range = computed<DateRange>(() => {
  switch (preset.value) {
    case 'last-12':
      return lastTwelveMonths()
    case 'this-fy':
      return financialYear(0)
    case 'last-fy':
      return financialYear(-1)
    case 'all':
      return {}
    case 'custom':
      return {
        date_from: custom.value.date_from || undefined,
        date_to: custom.value.date_to || undefined,
      }
  }
  return {}
})

const summary = ref<DashboardSummary | null>(null)
const months = ref<MonthFigures[]>([])
const ageing = ref<{ as_of: string; receivables: AgeingRow[]; payables: AgeingRow[] } | null>(null)
const topCustomers = ref<TopParty[]>([])
const topSuppliers = ref<TopParty[]>([])
const error = ref<string | null>(null)
const loading = ref(false)

let requestId = 0
async function load() {
  const id = ++requestId
  loading.value = true
  error.value = null
  try {
    if (consolidated.value) {
      const [s, m, a] = await Promise.all([
        getConsolidatedSummary(range.value),
        getConsolidatedMonthly(range.value),
        getConsolidatedAgeing(),
      ])
      if (id !== requestId) return
      summary.value = s.total
      perCompany.value = s.companies
      months.value = m.months
      ageing.value = a
      topCustomers.value = []
      topSuppliers.value = []
      return
    }
    const [s, m, a, c, p] = await Promise.all([
      getSummary(range.value),
      getMonthly(range.value),
      getAgeing(),
      getTopParties('customer', range.value),
      getTopParties('supplier', range.value),
    ])
    if (id !== requestId) return
    summary.value = s
    perCompany.value = []
    months.value = m.months
    ageing.value = a
    topCustomers.value = c
    topSuppliers.value = p
  } catch (e) {
    if (id === requestId) error.value = e instanceof ApiError ? e.message : 'Could not load the dashboard'
  } finally {
    if (id === requestId) loading.value = false
  }
}
watch([range, scope], load, { immediate: true, deep: true })

/** Opens one company's own dashboard, where figures link to their lists. */
function openCompany(id: number) {
  scope.value = 'company'
  auth.chooseCompany(id) // the page is rebuilt for that company
}

/** Links from a figure to the list it summarises, with the same date range. */
const rangeQuery = computed(() => ({
  ...(range.value.date_from ? { date_from: range.value.date_from } : {}),
  ...(range.value.date_to ? { date_to: range.value.date_to } : {}),
}))

interface Tile {
  label: string
  icon: IconName
  value: string
  note: string
  to: RouteLocationRaw
}

const flowTiles = computed<Tile[]>(() => {
  const s = summary.value
  if (!s) return []
  return [
    {
      label: 'Sales',
      icon: 'sales',
      value: s.sales_total,
      note: `${s.sales_count.toLocaleString('en-IN')} invoices`,
      to: { name: 'invoices', query: { type: 'sales', ...rangeQuery.value } },
    },
    {
      label: 'Purchases',
      icon: 'purchases',
      value: s.purchases_total,
      note: `${s.purchases_count.toLocaleString('en-IN')} invoices`,
      to: { name: 'invoices', query: { type: 'purchase', ...rangeQuery.value } },
    },
    {
      label: 'Money received',
      icon: 'moneyIn',
      value: s.received_total,
      note: 'from customers',
      to: { name: 'payments', query: { direction: 'in', ...rangeQuery.value } },
    },
    {
      label: 'Money paid',
      icon: 'moneyOut',
      value: s.paid_total,
      note: 'to suppliers',
      to: { name: 'payments', query: { direction: 'out', ...rangeQuery.value } },
    },
  ]
})

interface Balance {
  label: string
  note: string
  total: string
  overdue: string
  overdueCount: number
  /** overdue as a share of the total, 0 to 100 */
  share: number
  unallocated: string
  links: { total: RouteLocationRaw; overdue: RouteLocationRaw; unallocated: RouteLocationRaw }
}

const balances = computed<Balance[]>(() => {
  const s = summary.value
  if (!s) return []
  const share = (part: string, whole: string) =>
    Number(whole) > 0 ? Math.min(100, (Number(part) / Number(whole)) * 100) : 0
  const links = (type: 'sales' | 'purchase', direction: 'in' | 'out') => ({
    total: { name: 'invoices', query: { type, status: 'open', sort: 'due_date' } },
    overdue: { name: 'invoices', query: { type, overdue: 'true', sort: 'due_date' } },
    unallocated: { name: 'payments', query: { direction, unallocated: 'true' } },
  })
  return [
    {
      label: 'Receivables',
      note: 'owed to us',
      total: s.receivables,
      overdue: s.overdue_receivables,
      overdueCount: s.overdue_sales_count,
      share: share(s.overdue_receivables, s.receivables),
      unallocated: s.unallocated_received,
      links: links('sales', 'in'),
    },
    {
      label: 'Payables',
      note: 'we owe',
      total: s.payables,
      overdue: s.overdue_payables,
      overdueCount: s.overdue_purchases_count,
      share: share(s.overdue_payables, s.payables),
      unallocated: s.unallocated_paid,
      links: links('purchase', 'out'),
    },
  ]
})
/** Lists belong to one company, so the added-up figures do not link anywhere. */
const linkTag = computed(() => (consolidated.value ? 'span' : RouterLink))

const monthLabels = computed(() => months.value.map((m) => month(m.month)))
const tradeSeries = computed(() => [
  { label: 'Sales', side: 'customer' as const, values: months.value.map((m) => Number(m.sales)) },
  {
    label: 'Purchases',
    side: 'supplier' as const,
    values: months.value.map((m) => Number(m.purchases)),
  },
])
const cashSeries = computed(() => [
  {
    label: 'Received',
    side: 'customer' as const,
    values: months.value.map((m) => Number(m.received)),
  },
  { label: 'Paid', side: 'supplier' as const, values: months.value.map((m) => Number(m.paid)) },
])

const bucketNames: Record<string, string> = {
  current: 'Not yet due',
  '1-30': '1–30 days overdue',
  '31-60': '31–60 days overdue',
  '61-90': '61–90 days overdue',
  '90+': 'Over 90 days overdue',
}

/** Bar length in the ageing table: every bar is measured against the largest amount shown. */
const largestAge = computed(() =>
  Math.max(
    1,
    ...[...(ageing.value?.receivables ?? []), ...(ageing.value?.payables ?? [])].map((row) =>
      Number(row.amount),
    ),
  ),
)
const ageWidth = (amount: string | undefined) =>
  `${(Number(amount ?? 0) / largestAge.value) * 100}%`

const presets: { value: Preset; label: string }[] = [
  { value: 'last-12', label: 'Last 12 months' },
  { value: 'this-fy', label: 'This financial year' },
  { value: 'last-fy', label: 'Last financial year' },
  { value: 'all', label: 'All time' },
  { value: 'custom', label: 'Custom' },
]
</script>

<template>
  <section class="space-y-6">
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 class="page-title">Dashboard</h1>
        <p v-if="summary" class="page-note">
          {{ consolidated ? `All my companies (${auth.companies.length})` : auth.company?.name }},
          {{ summary.date_from ? day(summary.date_from) : 'start' }} –
          {{ summary.date_to ? day(summary.date_to) : 'today' }}
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <div v-if="auth.companies.length > 1" class="segmented" role="tablist" aria-label="Companies">
          <button
            v-for="option in [
              { value: 'company', label: 'This company' },
              { value: 'all', label: 'All my companies' },
            ] as const"
            :key="option.value"
            role="tab"
            :aria-selected="scope === option.value"
            @click="scope = option.value"
          >
            {{ option.label }}
          </button>
        </div>
        <select v-model="preset" aria-label="Period" class="input input-auto">
          <option v-for="p in presets" :key="p.value" :value="p.value">{{ p.label }}</option>
        </select>
        <template v-if="preset === 'custom'">
          <input v-model="custom.date_from" type="date" aria-label="From" class="input input-auto" />
          <span class="text-muted">to</span>
          <input v-model="custom.date_to" type="date" aria-label="To" class="input input-auto" />
        </template>
      </div>
    </div>

    <ErrorNote v-if="error" :text="error" />
    <PageSkeleton v-if="!summary && loading" />

    <div v-if="summary" class="space-y-6 transition-opacity" :class="loading ? 'opacity-60' : ''">
      <!-- the period -->
      <div class="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        <component
          :is="consolidated ? 'div' : RouterLink"
          v-for="tile in flowTiles"
          :key="tile.label"
          :to="consolidated ? undefined : tile.to"
          class="card p-4 sm:p-5"
          :class="consolidated ? '' : 'card-link'"
        >
          <div class="flex items-center justify-between">
            <span class="font-medium text-ink2">{{ tile.label }}</span>
            <span class="hidden size-8 items-center justify-center rounded-lg bg-brand-soft text-link sm:flex">
              <AppIcon :name="tile.icon" />
            </span>
          </div>
          <div
            class="mt-2 font-display text-lg font-semibold tracking-tight sm:text-2xl"
            :title="money(tile.value)"
          >
            {{ moneyWhole(tile.value) }}
          </div>
          <div class="text-muted">{{ tile.note }}</div>
        </component>
      </div>

      <!-- balances today -->
      <div class="grid gap-4 lg:grid-cols-3">
        <div v-for="balance in balances" :key="balance.label" class="card flex flex-col p-5">
          <div class="flex items-baseline justify-between gap-2">
            <h2 class="card-title">{{ balance.label }}</h2>
            <span class="text-xs text-muted">{{ balance.note }}, {{ day(summary.as_of) }}</span>
          </div>
          <component
            :is="linkTag"
            :to="consolidated ? undefined : balance.links.total"
            class="mt-2 self-start font-display text-3xl font-semibold tracking-tight"
            :class="consolidated ? '' : 'hover:text-link'"
            :title="money(balance.total)"
          >
            {{ moneyWhole(balance.total) }}
          </component>
          <div
            class="mt-4 h-2 overflow-hidden rounded-full bg-neutral-soft"
            role="img"
            :aria-label="`${Math.round(balance.share)}% of ${balance.label.toLowerCase()} is overdue`"
          >
            <div class="h-full rounded-full bg-danger" :style="{ width: `${balance.share}%` }" />
          </div>
          <dl class="mt-3 space-y-1">
            <div class="flex flex-wrap justify-between gap-x-3">
              <dt class="text-muted">
                Overdue, {{ balance.overdueCount.toLocaleString('en-IN') }} invoices
              </dt>
              <dd class="tabular-nums">
                <component
                  :is="linkTag"
                  :to="consolidated ? undefined : balance.links.overdue"
                  class="font-medium"
                  :class="[
                    Number(balance.overdue) > 0 ? 'text-danger-text' : '',
                    consolidated ? '' : 'underline-offset-4 hover:underline',
                  ]"
                >
                  {{ money(balance.overdue) }}
                </component>
              </dd>
            </div>
            <div class="flex flex-wrap justify-between gap-x-3">
              <dt class="text-muted">Payments not applied to an invoice</dt>
              <dd class="tabular-nums">
                <component
                  :is="linkTag"
                  :to="consolidated ? undefined : balance.links.unallocated"
                  :class="consolidated ? '' : 'underline-offset-4 hover:underline'"
                >
                  {{ money(balance.unallocated) }}
                </component>
              </dd>
            </div>
          </dl>
        </div>

        <div class="card flex flex-col p-5">
          <h2 class="card-title">Records to review</h2>
          <p class="mt-2 font-display text-3xl font-semibold tracking-tight">
            {{ summary.open_flags.toLocaleString('en-IN') }}
          </p>
          <p class="mt-1 text-muted">
            Flagged by detection and not closed yet. A flag means worth a look, not wrong.
          </p>
          <div v-if="!consolidated" class="mt-auto pt-4">
            <RouterLink
              to="/investigation"
              class="btn"
              :class="summary.open_flags > 0 ? 'btn-primary' : 'btn-secondary'"
            >
              <AppIcon name="shield" :size="16" /> Open the queue
            </RouterLink>
          </div>
        </div>
      </div>

      <div v-if="consolidated" class="card">
        <div class="p-5 pb-3">
          <h2 class="card-title">By company</h2>
          <p class="text-muted">Each company's own figures; the totals above add these up.</p>
        </div>
        <div class="table-wrap">
          <table class="table table-hover">
            <thead>
              <tr>
                <th>Company</th>
                <th class="num">Sales</th>
                <th class="num">Purchases</th>
                <th class="num">Receivables</th>
                <th class="num">Payables</th>
                <th class="num">To review</th>
                <th><span class="sr-only">Open</span></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in perCompany" :key="row.company.id">
                <td class="font-medium">{{ row.company.name }}</td>
                <td class="num">{{ money(row.summary.sales_total) }}</td>
                <td class="num">{{ money(row.summary.purchases_total) }}</td>
                <td class="num">{{ money(row.summary.receivables) }}</td>
                <td class="num">{{ money(row.summary.payables) }}</td>
                <td class="num">{{ row.summary.open_flags }}</td>
                <td class="num">
                  <button type="button" class="link" @click="openCompany(row.company.id)">Open</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div>
        <div class="grid gap-4 lg:grid-cols-2">
          <TrendChart
            title="Sales and purchases by month"
            kind="bar"
            :labels="monthLabels"
            :series="tradeSeries"
          />
          <TrendChart
            title="Money received and paid by month"
            kind="line"
            :labels="monthLabels"
            :series="cashSeries"
          />
        </div>
        <p class="mt-2 text-xs text-muted">
          Money received and paid is cash movement, not profit: it is not a profit and loss statement.
        </p>
      </div>

      <div v-if="ageing" class="card">
        <div class="p-5 pb-3">
          <h2 class="card-title">Ageing of unpaid invoices</h2>
          <p class="text-muted">As of {{ day(ageing.as_of) }}, whatever the period above.</p>
        </div>
        <div class="table-wrap">
          <table class="table">
            <thead>
              <tr>
                <th>Age</th>
                <th class="num">Receivables</th>
                <th class="num">Invoices</th>
                <th class="num">Payables</th>
                <th class="num">Invoices</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, index) in ageing.receivables" :key="row.bucket">
                <td class="whitespace-nowrap">{{ bucketNames[row.bucket] }}</td>
                <td class="num w-1/3">
                  {{ money(row.amount) }}
                  <div class="mt-1.5 ml-auto h-1.5 rounded-full bg-customer" :style="{ width: ageWidth(row.amount) }" />
                </td>
                <td class="num text-muted">{{ row.count }}</td>
                <td class="num w-1/3">
                  {{ money(ageing.payables[index]?.amount ?? 0) }}
                  <div
                    class="mt-1.5 ml-auto h-1.5 rounded-full bg-supplier"
                    :style="{ width: ageWidth(ageing.payables[index]?.amount) }"
                  />
                </td>
                <td class="num text-muted">{{ ageing.payables[index]?.count ?? 0 }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="!consolidated" class="grid gap-4 lg:grid-cols-2">
        <div
          v-for="block in [
            { title: 'Top customers', rows: topCustomers, verb: 'Sold' },
            { title: 'Top suppliers', rows: topSuppliers, verb: 'Bought' },
          ]"
          :key="block.title"
          class="card min-w-0"
        >
          <h2 class="card-title p-5 pb-3">{{ block.title }} in this period</h2>
          <p v-if="block.rows.length === 0" class="px-5 pb-5 text-muted">
            No invoices in this period.
          </p>
          <div v-else class="table-wrap">
            <table class="table table-hover">
              <thead>
                <tr>
                  <th>Name</th>
                  <th class="num">{{ block.verb }}</th>
                  <th class="num">Unpaid on these</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in block.rows" :key="row.party.id">
                  <td>
                    <RouterLink :to="`/parties/${row.party.id}`" class="link">
                      {{ row.party.name }}
                    </RouterLink>
                  </td>
                  <td class="num">{{ money(row.invoiced) }}</td>
                  <td class="num">{{ money(row.outstanding) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
