<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ApiError } from '../api/client'
import {
  getComparison,
  getConsolidatedForecast,
  getForecast,
  getPaymentBehaviour,
  getPriceTrends,
  makeForecast,
  METHOD_NAMES,
  type Backtest,
  type Comparison,
  type ConsolidatedForecast,
  type Forecast,
  type ForecastPoint,
  type PaymentBehaviour,
  type PriceTrend,
  type SeriesForecast,
  type SeriesName,
} from '../api/forecast'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import ErrorNote from '../components/ErrorNote.vue'
import ForecastChart from '../components/ForecastChart.vue'
import OpeningBalanceCard from '../components/OpeningBalanceCard.vue'
import PageSkeleton from '../components/PageSkeleton.vue'
import TrendChart from '../components/TrendChart.vue'
import { day, money, moneyWhole, month, when } from '../format'
import { useAuthStore } from '../stores/auth'
import { toast } from '../ui/feedback'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const tabs = [
  { value: 'forecast', label: 'Forecast' },
  { value: 'compare', label: 'Actual and predicted' },
  { value: 'customers', label: 'How customers pay' },
  { value: 'prices', label: 'Supplier prices' },
] as const
type Tab = (typeof tabs)[number]['value']
const tab = computed<Tab>(() => tabs.find((t) => t.value === route.query.tab)?.value ?? 'forecast')
const openTab = (value: Tab) => router.replace({ query: value === 'forecast' ? {} : { tab: value } })

/** "all": the forecasts of every company the user belongs to, added up (read-only). */
const scope = ref<'company' | 'all'>('company')
const consolidated = computed(() => scope.value === 'all')

const forecast = ref<Forecast | null>(null)
const all = ref<ConsolidatedForecast | null>(null)
const comparison = ref<Comparison | null>(null)
const behaviour = ref<PaymentBehaviour | null>(null)
const prices = ref<PriceTrend[] | null>(null)
const error = ref<string | null>(null)
const loading = ref(false)
const making = ref(false)

const failure = (e: unknown, what: string) =>
  e instanceof ApiError ? e.message : `Could not load ${what}`

async function loadForecast() {
  loading.value = true
  error.value = null
  try {
    if (consolidated.value) all.value = await getConsolidatedForecast()
    else forecast.value = await getForecast()
  } catch (e) {
    error.value = failure(e, 'the forecast')
  } finally {
    loading.value = false
  }
}

async function loadTab() {
  error.value = null
  try {
    if (tab.value === 'compare' && !comparison.value) comparison.value = await getComparison()
    if (tab.value === 'customers' && !behaviour.value) behaviour.value = await getPaymentBehaviour()
    if (tab.value === 'prices' && !prices.value) {
      const found = await getPriceTrends()
      prices.value = found.items
      picked.value = found.items[0]?.item ?? null
    }
  } catch (e) {
    error.value = failure(e, 'this page')
  }
}

async function update() {
  making.value = true
  error.value = null
  try {
    forecast.value = await makeForecast()
    comparison.value = null // a new run may change what can be compared
    toast('The forecast is updated.')
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not make the forecast'
  } finally {
    making.value = false
  }
}

watch(scope, loadForecast)
watch(tab, loadTab)
onMounted(() => {
  loadForecast()
  loadTab()
})

// ---------- what the forecast page shows ----------

/** The series as drawn: a company's own forecast, or the sum over companies. */
interface Shown {
  series: SeriesName
  label: string
  side: 'customer' | 'supplier' | 'brand'
  history: { month: string; actual: string }[]
  points: ForecastPoint[]
  detail: SeriesForecast | null
}
const SIDES: Record<SeriesName, Shown['side']> = {
  sales: 'customer',
  cash_in: 'customer',
  purchases: 'supplier',
  cash_out: 'supplier',
  cash_balance: 'brand',
}
const TITLES: Record<SeriesName, string> = {
  sales: 'Sales invoiced each month',
  purchases: 'Purchases invoiced each month',
  cash_in: 'Money received each month',
  cash_out: 'Money paid each month',
  cash_balance: 'Expected cash balance at the end of each month',
}
const shown = computed<Shown[]>(() => {
  if (consolidated.value) {
    return (all.value?.series ?? []).map((s) => ({
      series: s.series,
      label: s.label,
      side: SIDES[s.series],
      history: s.history,
      points: s.points.map((p) => ({ ...p, actual: null, complete: false })),
      detail: null,
    }))
  }
  return (forecast.value?.series ?? []).map((s) => ({
    series: s.series,
    label: s.label,
    side: SIDES[s.series],
    history: s.history,
    points: s.points,
    detail: s,
  }))
})
const byName = (name: SeriesName) => shown.value.find((s) => s.series === name)
const flows: SeriesName[] = ['sales', 'purchases', 'cash_in', 'cash_out']
const balance = computed(() => byName('cash_balance'))
/** Notes the series cards do not already show. */
const otherNotes = computed(() => {
  const onCards = new Set(shown.value.map((s) => s.detail?.note).filter(Boolean))
  return (forecast.value?.notes ?? []).filter((n) => !onCards.has(n))
})

const total = (points: ForecastPoint[]) => points.reduce((sum, p) => sum + Number(p.predicted), 0)
const lastBalance = computed(() => balance.value?.points.at(-1) ?? null)
const horizon = computed(() => {
  const months = consolidated.value ? all.value?.months : forecast.value?.months
  return months?.length ? `${month(months[0])} to ${month(months.at(-1)!)}` : ''
})

interface Tile {
  label: string
  value: number
  note: string
}
const tiles = computed<Tile[]>(() => {
  const out: Tile[] = []
  const names: [SeriesName, string][] = [
    ['sales', 'Expected sales'],
    ['purchases', 'Expected purchases'],
    ['cash_in', 'Expected money in'],
    ['cash_out', 'Expected money out'],
  ]
  for (const [name, label] of names) {
    const s = byName(name)
    if (s) out.push({ label, value: total(s.points), note: `${s.points.length} months, estimate` })
  }
  if (lastBalance.value) {
    out.push({
      label: 'Expected balance',
      value: Number(lastBalance.value.predicted),
      note: `end of ${month(lastBalance.value.month)}, estimate`,
    })
  }
  return out
})

function errorText(backtest: Backtest | null): string {
  if (!backtest) return 'Too little history to test this method on the past.'
  const share = backtest.wape === null ? '' : ` (${(backtest.wape * 100).toFixed(0)}% of what happened)`
  return `In the last 6 months this method was off by ${money(backtest.mae)} a month on average${share}.`
}

const coverageText = (backtest: Backtest | null) =>
  backtest?.coverage == null
    ? ''
    : `${Math.round(backtest.coverage * 6)} of those 6 months fell inside the range.`

const methodName = (method: string) => METHOD_NAMES[method] ?? method
const percent = (value: number | null) => (value === null ? '—' : `${(value * 100).toFixed(0)}%`)

// ---------- how customers pay ----------

const overdueLabels = computed(() => behaviour.value?.overdue_trend.map((p) => month(p.month)) ?? [])
const overdueSeries = computed(() => [
  {
    label: 'Overdue receivables',
    side: 'customer' as const,
    values: behaviour.value?.overdue_trend.map((p) => Number(p.receivable_overdue)) ?? [],
  },
  {
    label: 'Overdue payables',
    side: 'supplier' as const,
    values: behaviour.value?.overdue_trend.map((p) => Number(p.payable_overdue)) ?? [],
  },
])
const trendStyle = {
  slower: { label: 'Paying slower', css: 'badge-red' },
  faster: { label: 'Paying faster', css: 'badge-teal' },
  steady: { label: 'Steady', css: 'badge-neutral' },
} as const

// ---------- supplier prices ----------

const picked = ref<string | null>(null)
const pickedItem = computed(() => prices.value?.find((p) => p.item === picked.value) ?? null)
const priceLabels = computed(() => pickedItem.value?.months.map((m) => month(m.month)) ?? [])
const priceSeries = computed(() => [
  {
    label: 'Average unit price',
    side: 'supplier' as const,
    values: pickedItem.value?.months.map((m) => Number(m.price)) ?? [],
  },
])
const signed = (value: number | null) =>
  value === null ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(1)}%`

const hasForecast = computed(() => (consolidated.value ? !!all.value?.series.length : !!forecast.value?.run))
const cash = (name: SeriesName) => forecast.value?.cash[name] ?? null
</script>

<template>
  <section class="space-y-6">
    <div class="flex flex-wrap items-start justify-between gap-4">
      <div class="min-w-0">
        <div class="flex flex-wrap items-center gap-3">
          <h1 class="page-title">Forecast</h1>
          <span class="badge badge-amber">Estimate</span>
        </div>
        <p class="page-note">
          Where sales, purchases and cash are likely to go over the next six months, worked out from
          this company's own history. An estimate is not a promise: each figure comes with a range
          and the error the method made on the past.
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <div v-if="auth.companies.length > 1 && tab === 'forecast'" class="segmented" role="tablist" aria-label="Companies">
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
        <button
          v-if="auth.canWrite && !consolidated && tab === 'forecast'"
          class="btn btn-primary"
          :disabled="making"
          @click="update"
        >
          <AppIcon name="play" :size="16" />
          {{ making ? 'Working…' : forecast?.run ? 'Update forecast' : 'Make forecast' }}
        </button>
      </div>
    </div>

    <div class="max-w-full overflow-x-auto">
      <div class="segmented" role="tablist" aria-label="Forecast pages">
        <button
          v-for="item in tabs"
          :key="item.value"
          role="tab"
          :aria-selected="tab === item.value"
          @click="openTab(item.value)"
        >
          {{ item.label }}
        </button>
      </div>
    </div>
    <ErrorNote v-if="error" :text="error" />

    <!-- ===================== forecast ===================== -->
    <template v-if="tab === 'forecast'">
      <PageSkeleton v-if="loading && !forecast && !all" />

      <template v-else-if="consolidated">
        <div v-if="all" class="space-y-6">
          <div class="card p-5">
            <h2 class="card-title">Companies in this total</h2>
            <p class="text-muted">
              The sum of each company's latest stored forecast. To change one, open that company and
              update its forecast.
            </p>
            <table class="table table-compact table-flush mt-2">
              <thead>
                <tr><th>Company</th><th>Forecast made from</th><th>Balance</th></tr>
              </thead>
              <tbody>
                <tr v-for="c in all.companies" :key="c.company.id">
                  <td>{{ c.company.name }}</td>
                  <td>
                    <template v-if="c.as_of">
                      {{ day(c.as_of) }}
                      <span v-if="c.stale" class="badge badge-amber ml-2">Earlier month</span>
                    </template>
                    <span v-else class="text-muted">No forecast yet</span>
                  </td>
                  <td>{{ c.run_id ? (c.has_balance ? 'Included' : 'No opening balance') : '—' }}</td>
                </tr>
              </tbody>
            </table>
            <p v-for="note in all.notes" :key="note" class="mt-2 text-xs text-muted">{{ note }}</p>
          </div>
          <EmptyState
            v-if="!hasForecast"
            icon="sales"
            title="No company has a forecast yet"
            text="Open a company and make its forecast; the totals then appear here."
          />
          <template v-else>
            <div class="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-5">
              <div v-for="tile in tiles" :key="tile.label" class="card p-4 sm:p-5">
                <span class="font-medium text-ink2">{{ tile.label }}</span>
                <div class="mt-2 font-display text-lg font-semibold tracking-tight sm:text-2xl" :title="money(tile.value)">
                  {{ moneyWhole(tile.value) }}
                </div>
                <div class="text-muted">{{ tile.note }}</div>
              </div>
            </div>
            <div class="grid gap-4 xl:grid-cols-2">
              <div v-for="s in shown" :key="s.series" class="card p-5" :class="s.series === 'cash_balance' ? 'xl:col-span-2' : ''">
                <ForecastChart
                  :title="TITLES[s.series]"
                  :side="s.side"
                  :history="s.history"
                  :points="s.points"
                  :allow-negative="s.series === 'cash_balance'"
                />
              </div>
            </div>
          </template>
        </div>
      </template>

      <template v-else-if="forecast">
        <div v-if="!forecast.run" class="card">
          <EmptyState
            icon="sales"
            title="No forecast has been made yet"
            :text="
              auth.canWrite
                ? 'Make the first one from the books as they stand today. It takes a few seconds.'
                : 'An analyst or administrator of this company can make the first forecast.'
            "
          >
            <button v-if="auth.canWrite" class="btn btn-primary" :disabled="making" @click="update">
              {{ making ? 'Working…' : 'Make forecast' }}
            </button>
          </EmptyState>
        </div>

        <div v-else class="space-y-6" :class="loading || making ? 'opacity-60' : ''">
          <p class="text-muted">
            Made {{ when(forecast.run.created_at) }}<template v-if="forecast.run.made_by"> by {{ forecast.run.made_by }}</template>
            from the books as of {{ day(forecast.run.as_of) }} ({{ forecast.run.history_months }}
            months of history). Covers {{ horizon }}; the first month counts only the days still to
            come for money in and out.
          </p>
          <div v-if="forecast.stale" class="notice notice-warn" role="status">
            This forecast was made in an earlier month. Update it to include what has happened since.
          </div>
          <div v-if="forecast.opening_changed" class="notice notice-info" role="status">
            The opening balance was changed after this forecast was made. Update the forecast to use it.
          </div>

          <div class="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-5">
            <div v-for="tile in tiles" :key="tile.label" class="card p-4 sm:p-5">
              <span class="font-medium text-ink2">{{ tile.label }}</span>
              <div class="mt-2 font-display text-lg font-semibold tracking-tight sm:text-2xl" :title="money(tile.value)">
                {{ moneyWhole(tile.value) }}
              </div>
              <div class="text-muted">{{ tile.note }}</div>
            </div>
          </div>

          <div class="grid gap-4 xl:grid-cols-2">
            <div v-for="name in flows" :key="name" class="card p-5">
              <template v-if="byName(name)">
                <ForecastChart
                  :title="TITLES[name]"
                  :side="SIDES[name]"
                  :history="byName(name)!.history"
                  :points="byName(name)!.points"
                />
                <dl class="mt-4 space-y-1 border-t border-line pt-3 text-sm">
                  <div class="flex flex-wrap justify-between gap-x-3">
                    <dt class="text-muted">Method</dt>
                    <dd class="font-medium">{{ byName(name)!.detail?.method_label }}</dd>
                  </div>
                  <div class="flex flex-wrap justify-between gap-x-3">
                    <dt class="text-muted">Tested on the past</dt>
                    <dd class="max-w-md text-right">
                      {{ errorText(byName(name)!.detail?.backtest ?? null) }}
                      {{ coverageText(byName(name)!.detail?.backtest ?? null) }}
                    </dd>
                  </div>
                </dl>
                <p v-if="byName(name)!.detail?.note" class="mt-2 text-xs text-muted">
                  {{ byName(name)!.detail?.note }}
                </p>
                <details v-if="byName(name)!.detail?.backtest" class="mt-3">
                  <summary class="link cursor-pointer">How the methods did on the last 6 months</summary>
                  <table class="table table-compact table-flush mt-2">
                    <thead>
                      <tr><th>Method</th><th class="num">Average error a month</th></tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="(mae, method) in byName(name)!.detail!.backtest!.candidates"
                        :key="method"
                      >
                        <td>
                          {{ methodName(String(method)) }}
                          <span v-if="method === byName(name)!.detail!.method" class="badge badge-teal ml-2">Used</span>
                        </td>
                        <td class="num">{{ money(mae) }}</td>
                      </tr>
                    </tbody>
                  </table>
                  <table class="table table-compact table-flush mt-3">
                    <thead>
                      <tr>
                        <th>Month</th>
                        <th class="num">Predicted then</th>
                        <th class="num">What happened</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr v-for="(m, i) in byName(name)!.detail!.backtest!.months" :key="m">
                        <td>{{ month(m) }}</td>
                        <td class="num">{{ money(byName(name)!.detail!.backtest!.predicted[i]) }}</td>
                        <td class="num">{{ money(byName(name)!.detail!.backtest!.actual[i]) }}</td>
                      </tr>
                    </tbody>
                  </table>
                </details>
              </template>
              <EmptyState v-else icon="sales" :title="`${TITLES[name]}: no forecast`" text="There is too little history for this figure." />
            </div>

            <div class="card p-5 xl:col-span-2">
              <template v-if="balance">
                <ForecastChart
                  :title="TITLES.cash_balance"
                  side="brand"
                  :history="[]"
                  :points="balance.points"
                  allow-negative
                />
                <p class="mt-3 text-sm text-muted">
                  Opening balance plus the money in and out since then, plus the forecast. The
                  range adds the two cash ranges, assuming their errors are independent. This is the
                  books' view: it ignores cash that never passes through an invoice or payment.
                </p>
              </template>
              <EmptyState
                v-else
                icon="bank"
                title="No expected balance"
                text="Enter an opening cash balance below to see where the bank balance is heading."
              />
            </div>
          </div>

          <div v-if="cash('cash_in')?.collection_pattern || cash('cash_out')?.collection_pattern" class="card p-5">
            <h2 class="card-title">Where the cash comes from</h2>
            <p class="text-muted">
              For money in and out the forecast adds two parts. The known part is the invoices
              already open, each expected on its due date plus how late that customer or supplier
              usually pays. The new part is the invoices not yet issued, paid out over the following
              months the way past invoices were.
            </p>
            <div class="mt-3 grid gap-6 lg:grid-cols-2">
              <div v-for="name in ['cash_in', 'cash_out'] as const" :key="name">
                <template v-if="cash(name) && byName(name)?.detail?.method === 'bottom_up'">
                  <h3 class="font-medium">{{ name === 'cash_in' ? 'Money in' : 'Money out' }}</h3>
                  <table class="table table-compact table-flush">
                    <thead>
                      <tr><th>Month</th><th class="num">Open invoices</th><th class="num">New invoices</th></tr>
                    </thead>
                    <tbody>
                      <tr v-for="(m, i) in forecast.months" :key="m">
                        <td>{{ month(m) }}</td>
                        <td class="num">{{ money(cash(name)!.known[i] ?? 0) }}</td>
                        <td class="num">{{ money(cash(name)!.future[i] ?? 0) }}</td>
                      </tr>
                    </tbody>
                  </table>
                  <p v-if="cash(name)!.left_out_count" class="mt-2 text-xs text-muted">
                    Not counted: {{ cash(name)!.left_out_count }} open invoices
                    ({{ money(cash(name)!.left_out_long_overdue) }}) that are more than 90 days past
                    even their expected day. They are probably disputed or forgotten.
                  </p>
                </template>
                <p v-else-if="cash(name)" class="text-muted">
                  {{ name === 'cash_in' ? 'Money in' : 'Money out' }} uses a direct forecast of the
                  payments (it did better in the test), so there is no split.
                </p>
              </div>
            </div>
          </div>

          <p v-if="otherNotes.length" class="text-xs text-muted">{{ otherNotes.join(' ') }}</p>
        </div>

        <OpeningBalanceCard :can-edit="auth.role === 'admin'" @saved="loadForecast" />
      </template>
    </template>

    <!-- ===================== actual and predicted ===================== -->
    <template v-else-if="tab === 'compare'">
      <PageSkeleton v-if="!comparison && !error" />
      <template v-else-if="comparison">
        <div class="card p-5">
          <h2 class="card-title">Forecasts against what happened</h2>
          <p class="text-muted">
            Every forecast is stored when it is made. Once a month has finished, the forecast made
            before it began is set against the real figure. A forecast made during the month, or
            after it, is not used.
          </p>
          <EmptyState
            v-if="!comparison.rows.length"
            icon="clock"
            title="Nothing to compare yet"
            text="The first comparison appears after the first month a stored forecast covers has ended. Until then, each series on the Forecast page shows how its method did on the past six months."
          />
          <template v-else>
            <div class="table-wrap mt-3">
              <table class="table">
                <thead>
                  <tr>
                    <th>Series</th>
                    <th class="num">Months</th>
                    <th class="num">Average error</th>
                    <th class="num">Error as a share</th>
                    <th class="num">Bias</th>
                    <th class="num">Inside the range</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in comparison.summary" :key="row.series">
                    <td>{{ row.label }}</td>
                    <td class="num">{{ row.months }}</td>
                    <td class="num">{{ money(row.mae) }}</td>
                    <td class="num">{{ percent(row.wape) }}</td>
                    <td class="num">{{ money(row.bias) }}</td>
                    <td class="num">{{ percent(row.in_range) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p class="mt-2 text-xs text-muted">
              Bias is the average of what happened minus what was predicted: positive means the
              forecasts ran low.
            </p>
          </template>
        </div>
        <div v-if="comparison.rows.length" class="card">
          <h2 class="card-title p-5 pb-3">Month by month</h2>
          <div class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th>Month</th>
                  <th>Series</th>
                  <th class="num">Predicted</th>
                  <th class="num">Range</th>
                  <th class="num">What happened</th>
                  <th class="num">Difference</th>
                  <th>Made on</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in comparison.rows" :key="`${row.series}-${row.month}`">
                  <td>{{ month(row.month) }}</td>
                  <td>{{ row.series.replace('_', ' ') }}</td>
                  <td class="num">{{ money(row.predicted) }}</td>
                  <td class="num text-muted">{{ moneyWhole(row.low) }} – {{ moneyWhole(row.high) }}</td>
                  <td class="num">{{ money(row.actual) }}</td>
                  <td class="num" :class="row.within_range ? '' : 'text-danger-text'">
                    {{ money(row.error) }}
                    <span v-if="!row.within_range" class="block text-xs">outside the range</span>
                  </td>
                  <td>{{ day(row.made_on) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </template>
    </template>

    <!-- ===================== how customers pay ===================== -->
    <template v-else-if="tab === 'customers'">
      <PageSkeleton v-if="!behaviour && !error" />
      <template v-else-if="behaviour">
        <div class="grid gap-4 lg:grid-cols-[1fr_2fr]">
          <div class="card p-5">
            <h2 class="card-title">On average</h2>
            <p class="mt-2 font-display text-3xl font-semibold">
              {{ behaviour.average_days_late === null ? '—' : `${behaviour.average_days_late} days` }}
            </p>
            <p class="text-muted">
              after the due date, over every invoice customers have paid in full. This is the delay
              the cash forecast adds to each open invoice.
            </p>
            <p v-if="behaviour.note" class="mt-3 text-xs text-muted">{{ behaviour.note }}</p>
          </div>
          <TrendChart
            title="Overdue balances at each month end"
            kind="line"
            :labels="overdueLabels"
            :series="overdueSeries"
          />
        </div>
        <div class="card">
          <div class="p-5 pb-3">
            <h2 class="card-title">Customers with money outstanding</h2>
            <p class="text-muted">
              Most overdue first. "Recent" is invoices settled in the last six months, "earlier"
              those before; a change of five days or more is called slower or faster.
            </p>
          </div>
          <div v-if="!behaviour.customers.length" class="px-5 pb-5 text-muted">No customer invoices yet.</div>
          <div v-else class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th>Customer</th>
                  <th class="num">Paid in full</th>
                  <th class="num">Days late, average</th>
                  <th class="num">Paid late</th>
                  <th class="num">Recent / earlier</th>
                  <th>Trend</th>
                  <th class="num">Open</th>
                  <th class="num">Overdue</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="c in behaviour.customers" :key="c.party.id">
                  <td>
                    <RouterLink :to="{ name: 'party', params: { id: c.party.id } }" class="link">{{ c.party.name }}</RouterLink>
                    <span class="block font-mono text-xs text-muted">{{ c.party.code }}</span>
                  </td>
                  <td class="num">{{ c.settled }}</td>
                  <td class="num">{{ c.average_days_late ?? '—' }}</td>
                  <td class="num">{{ percent(c.share_paid_late) }}</td>
                  <td class="num">{{ c.recent_days_late ?? '—' }} / {{ c.earlier_days_late ?? '—' }}</td>
                  <td>
                    <span v-if="c.trend" class="badge" :class="trendStyle[c.trend].css">{{ trendStyle[c.trend].label }}</span>
                    <span v-else class="text-muted">Too few</span>
                  </td>
                  <td class="num">{{ money(c.open_amount) }}</td>
                  <td class="num" :class="Number(c.overdue_amount) > 0 ? 'text-danger-text' : ''">{{ money(c.overdue_amount) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </template>
    </template>

    <!-- ===================== supplier prices ===================== -->
    <template v-else>
      <PageSkeleton v-if="!prices && !error" />
      <template v-else-if="prices">
        <EmptyState
          v-if="!prices.length"
          icon="purchases"
          title="No purchases to compare"
          text="Price trends appear once there are purchase invoices with items."
        />
        <div v-else class="grid grid-cols-1 items-start gap-4 lg:grid-cols-[3fr_2fr]">
          <div class="card min-w-0">
            <div class="p-5 pb-3">
              <h2 class="card-title">What each item cost, by month</h2>
              <p class="text-muted">
                The unit price before discounts, averaged by quantity over all suppliers of the item.
                The change compares the last three months with the same months a year earlier. Pick
                an item to see its months.
              </p>
            </div>
            <div class="table-wrap">
              <table class="table">
                <thead>
                  <tr>
                    <th>Item</th>
                    <th class="num">Suppliers</th>
                    <th class="num">Spent</th>
                    <th class="num">Latest price</th>
                    <th class="num">Change</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="item in prices"
                    :key="item.item"
                    class="cursor-pointer"
                    :class="item.item === picked ? 'bg-brand-soft' : ''"
                    @click="picked = item.item"
                  >
                    <td>
                      <button type="button" class="text-left font-medium" :aria-pressed="item.item === picked" @click.stop="picked = item.item">
                        {{ item.item }}
                      </button>
                    </td>
                    <td class="num">{{ item.suppliers }}</td>
                    <td class="num">{{ moneyWhole(item.spend) }}</td>
                    <td class="num">{{ money(item.latest_price) }}</td>
                    <td class="num" :title="item.compared">{{ signed(item.change_pct) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
          <div v-if="pickedItem" class="min-w-0">
            <TrendChart
              :title="pickedItem.item"
              kind="line"
              :labels="priceLabels"
              :series="priceSeries"
              :from-zero="false"
            />
            <p class="mt-2 text-xs text-muted">
              {{ signed(pickedItem.change_pct) }}: {{ pickedItem.compared }}.
            </p>
          </div>
        </div>
      </template>
    </template>
  </section>
</template>
