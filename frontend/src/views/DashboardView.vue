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
import TrendChart from '../components/TrendChart.vue'
import { day, isoToday, money, month } from '../format'
import { useAuthStore } from '../stores/auth'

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
  value: string
  note: string
  to?: RouteLocationRaw
  alert?: boolean
}

/** Lists belong to one company, so the added-up figures do not link anywhere. */
function linked(tiles: Tile[]): Tile[] {
  return consolidated.value ? tiles.map((tile) => ({ ...tile, to: undefined })) : tiles
}

const flowTiles = computed<Tile[]>(() => {
  const s = summary.value
  if (!s) return []
  return linked([
    {
      label: 'Sales',
      value: money(s.sales_total),
      note: `${s.sales_count} invoices`,
      to: { name: 'invoices', query: { type: 'sales', ...rangeQuery.value } },
    },
    {
      label: 'Purchases',
      value: money(s.purchases_total),
      note: `${s.purchases_count} invoices`,
      to: { name: 'invoices', query: { type: 'purchase', ...rangeQuery.value } },
    },
    {
      label: 'Money received',
      value: money(s.received_total),
      note: 'from customers',
      to: { name: 'payments', query: { direction: 'in', ...rangeQuery.value } },
    },
    {
      label: 'Money paid',
      value: money(s.paid_total),
      note: 'to suppliers',
      to: { name: 'payments', query: { direction: 'out', ...rangeQuery.value } },
    },
  ])
})

const balanceTiles = computed<Tile[]>(() => {
  const s = summary.value
  if (!s) return []
  return linked([
    {
      label: 'Receivables',
      value: money(s.receivables),
      note: 'owed to us',
      to: { name: 'invoices', query: { type: 'sales', status: 'open', sort: 'due_date' } },
    },
    {
      label: 'Overdue receivables',
      value: money(s.overdue_receivables),
      note: `${s.overdue_sales_count} invoices past due`,
      to: { name: 'invoices', query: { type: 'sales', overdue: 'true', sort: 'due_date' } },
      alert: Number(s.overdue_receivables) > 0,
    },
    {
      label: 'Payables',
      value: money(s.payables),
      note: 'we owe',
      to: { name: 'invoices', query: { type: 'purchase', status: 'open', sort: 'due_date' } },
    },
    {
      label: 'Overdue payables',
      value: money(s.overdue_payables),
      note: `${s.overdue_purchases_count} invoices past due`,
      to: { name: 'invoices', query: { type: 'purchase', overdue: 'true', sort: 'due_date' } },
      alert: Number(s.overdue_payables) > 0,
    },
    {
      label: 'Unallocated received',
      value: money(s.unallocated_received),
      note: 'not applied to any invoice',
      to: { name: 'payments', query: { direction: 'in', unallocated: 'true' } },
    },
    {
      label: 'Unallocated paid',
      value: money(s.unallocated_paid),
      note: 'not applied to any invoice',
      to: { name: 'payments', query: { direction: 'out', unallocated: 'true' } },
    },
    {
      label: 'Open flags',
      value: String(s.open_flags),
      note: 'from the latest detection run',
      to: { name: 'detection' },
      alert: s.open_flags > 0,
    },
  ])
})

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

const presets: { value: Preset; label: string }[] = [
  { value: 'last-12', label: 'Last 12 months' },
  { value: 'this-fy', label: 'This financial year' },
  { value: 'last-fy', label: 'Last financial year' },
  { value: 'all', label: 'All time' },
  { value: 'custom', label: 'Custom' },
]

const control =
  'rounded border border-slate-300 bg-white px-3 py-1.5 text-sm focus:border-slate-500 focus:outline-none'
</script>

<template>
  <section class="space-y-6">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h2 class="text-lg font-medium">
        Dashboard
        <span class="font-normal text-slate-500">
          — {{ consolidated ? `all my companies (${auth.companies.length})` : auth.company?.name }}
        </span>
      </h2>
      <div class="flex flex-wrap items-center gap-2">
        <div
          v-if="auth.companies.length > 1"
          class="flex rounded border border-slate-300 bg-white text-sm"
          role="tablist"
        >
          <button
            v-for="option in [
              { value: 'company', label: 'This company' },
              { value: 'all', label: 'All my companies' },
            ] as const"
            :key="option.value"
            role="tab"
            :aria-selected="scope === option.value"
            class="px-3 py-1.5 first:rounded-l last:rounded-r"
            :class="scope === option.value ? 'bg-slate-900 text-white' : 'hover:bg-slate-50'"
            @click="scope = option.value"
          >
            {{ option.label }}
          </button>
        </div>
        <select v-model="preset" aria-label="Period" :class="control">
          <option v-for="p in presets" :key="p.value" :value="p.value">{{ p.label }}</option>
        </select>
        <template v-if="preset === 'custom'">
          <input v-model="custom.date_from" type="date" aria-label="From" :class="control" />
          <span class="text-sm text-slate-500">to</span>
          <input v-model="custom.date_to" type="date" aria-label="To" :class="control" />
        </template>
        <span v-if="loading" class="text-sm text-slate-500">Loading…</span>
      </div>
    </div>

    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <template v-if="summary">
      <div>
        <h3 class="text-sm font-medium text-slate-600">
          In this period
          <span class="font-normal">
            ({{ summary.date_from ? day(summary.date_from) : 'start' }} –
            {{ summary.date_to ? day(summary.date_to) : 'today' }})
          </span>
        </h3>
        <div class="mt-2 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <component
            :is="tile.to ? RouterLink : 'div'"
            v-for="tile in flowTiles"
            :key="tile.label"
            :to="tile.to"
            class="rounded-lg border border-slate-200 bg-white p-4"
            :class="tile.to ? 'hover:border-slate-400' : ''"
          >
            <div class="text-sm text-slate-600">{{ tile.label }}</div>
            <div class="mt-1 text-xl font-semibold tabular-nums">{{ tile.value }}</div>
            <div class="text-xs text-slate-500">{{ tile.note }}</div>
          </component>
        </div>
      </div>

      <div>
        <h3 class="text-sm font-medium text-slate-600">
          Balances today <span class="font-normal">({{ day(summary.as_of) }}, any period)</span>
        </h3>
        <div class="mt-2 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <component
            :is="tile.to ? RouterLink : 'div'"
            v-for="tile in balanceTiles"
            :key="tile.label"
            :to="tile.to"
            class="rounded-lg border border-slate-200 bg-white p-4"
            :class="tile.to ? 'hover:border-slate-400' : ''"
          >
            <div class="text-sm text-slate-600">{{ tile.label }}</div>
            <div
              class="mt-1 text-xl font-semibold tabular-nums"
              :class="tile.alert ? 'text-red-700' : ''"
            >
              {{ tile.value }}
            </div>
            <div class="text-xs text-slate-500">{{ tile.note }}</div>
          </component>
        </div>
      </div>

      <div v-if="consolidated" class="rounded-lg border border-slate-200 bg-white p-4">
        <h3 class="font-medium">
          By company
          <span class="text-sm font-normal text-slate-500">
            each company's own figures; the totals above add these up
          </span>
        </h3>
        <div class="overflow-x-auto">
          <table class="mt-3 w-full text-left text-sm tabular-nums">
            <thead class="text-slate-600">
              <tr>
                <th class="py-1 font-medium">Company</th>
                <th class="py-1 text-right font-medium">Sales</th>
                <th class="py-1 text-right font-medium">Purchases</th>
                <th class="py-1 text-right font-medium">Receivables</th>
                <th class="py-1 text-right font-medium">Payables</th>
                <th class="py-1 text-right font-medium">Open flags</th>
                <th class="py-1"><span class="sr-only">Open</span></th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in perCompany"
                :key="row.company.id"
                class="border-t border-slate-100"
              >
                <td class="py-1.5">{{ row.company.name }}</td>
                <td class="py-1.5 text-right">{{ money(row.summary.sales_total) }}</td>
                <td class="py-1.5 text-right">{{ money(row.summary.purchases_total) }}</td>
                <td class="py-1.5 text-right">{{ money(row.summary.receivables) }}</td>
                <td class="py-1.5 text-right">{{ money(row.summary.payables) }}</td>
                <td class="py-1.5 text-right">{{ row.summary.open_flags }}</td>
                <td class="py-1.5 text-right">
                  <button type="button" class="underline" @click="openCompany(row.company.id)">
                    Open
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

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
      <p class="text-xs text-slate-500">
        Money received and paid is cash movement, not profit: it is not a profit and loss statement.
      </p>

      <div v-if="ageing" class="rounded-lg border border-slate-200 bg-white p-4">
        <h3 class="font-medium">
          Ageing <span class="text-sm font-normal text-slate-500">as of {{ day(ageing.as_of) }}</span>
        </h3>
        <table class="mt-3 w-full text-left text-sm tabular-nums">
          <thead class="text-slate-600">
            <tr>
              <th class="py-1 font-medium">Age</th>
              <th class="py-1 text-right font-medium">Receivables</th>
              <th class="py-1 text-right font-medium">Invoices</th>
              <th class="py-1 text-right font-medium">Payables</th>
              <th class="py-1 text-right font-medium">Invoices</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(row, index) in ageing.receivables"
              :key="row.bucket"
              class="border-t border-slate-100"
            >
              <td class="py-1.5">{{ bucketNames[row.bucket] }}</td>
              <td class="py-1.5 text-right">{{ money(row.amount) }}</td>
              <td class="py-1.5 text-right text-slate-500">{{ row.count }}</td>
              <td class="py-1.5 text-right">{{ money(ageing.payables[index]?.amount ?? 0) }}</td>
              <td class="py-1.5 text-right text-slate-500">
                {{ ageing.payables[index]?.count ?? 0 }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="!consolidated" class="grid gap-4 lg:grid-cols-2">
        <div
          v-for="block in [
            { title: 'Top customers', rows: topCustomers, verb: 'Sold' },
            { title: 'Top suppliers', rows: topSuppliers, verb: 'Bought' },
          ]"
          :key="block.title"
          class="rounded-lg border border-slate-200 bg-white p-4"
        >
          <h3 class="font-medium">
            {{ block.title }}
            <span class="text-sm font-normal text-slate-500">in this period</span>
          </h3>
          <p v-if="block.rows.length === 0" class="mt-2 text-sm text-slate-500">None.</p>
          <table v-else class="mt-3 w-full text-left text-sm tabular-nums">
            <thead class="text-slate-600">
              <tr>
                <th class="py-1 font-medium">Party</th>
                <th class="py-1 text-right font-medium">{{ block.verb }}</th>
                <th class="py-1 text-right font-medium">Unpaid on these</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in block.rows" :key="row.party.id" class="border-t border-slate-100">
                <td class="py-1.5">
                  <RouterLink :to="`/parties/${row.party.id}`" class="hover:underline">
                    {{ row.party.name }}
                  </RouterLink>
                </td>
                <td class="py-1.5 text-right">{{ money(row.invoiced) }}</td>
                <td class="py-1.5 text-right">{{ money(row.outstanding) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>
  </section>
</template>
