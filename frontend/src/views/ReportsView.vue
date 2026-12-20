<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter, type LocationQueryRaw } from 'vue-router'
import { ApiError } from '../api/client'
import {
  ACCEPTS,
  CASE_STATUSES,
  downloadReport,
  getReport,
  INVOICE_STATUSES,
  REPORTS,
  type Cell,
  type CellKind,
  type FilterName,
  type Report,
  type ReportFigure,
  type ReportName,
  type ReportQuery,
} from '../api/reports'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import ErrorNote from '../components/ErrorNote.vue'
import PageSkeleton from '../components/PageSkeleton.vue'
import PaginationBar from '../components/PaginationBar.vue'
import PartyFilter from '../components/PartyFilter.vue'
import { day, money, moneyWhole } from '../format'
import { toast } from '../ui/feedback'

const PAGE_SIZES = [10, 25, 50, 100]

const route = useRoute()
const router = useRouter()

function text(name: string): string {
  const value = route.query[name]
  return typeof value === 'string' ? value : ''
}

// ---------- what is asked for, kept in the address so a link or Back returns to it ----------

const name = computed<ReportName>(() => {
  const asked = route.params.name
  return REPORTS.find((r) => r.name === asked)?.name ?? 'sales'
})
const info = computed(() => REPORTS.find((r) => r.name === name.value)!)
const accepts = (filter: FilterName) => ACCEPTS[name.value].includes(filter)
const isSummary = computed(() => name.value === 'financial-summary')

/** Only the filters the chosen report accepts: the API refuses the others. */
const query = computed<ReportQuery>(() => {
  const found: ReportQuery = {}
  if (accepts('date_from') && text('date_from')) found.date_from = text('date_from')
  if (accepts('date_to') && text('date_to')) found.date_to = text('date_to')
  const party = Number(text('party_id'))
  if (accepts('party_id') && Number.isInteger(party) && party > 0) found.party_id = party
  if (accepts('status') && text('status')) found.status = text('status')
  if (accepts('overdue') && ['true', 'false'].includes(text('overdue')))
    found.overdue = text('overdue') as 'true' | 'false'
  if (accepts('level') && text('level')) found.level = text('level')
  if (accepts('type') && text('type')) found.type = text('type')
  return found
})
const page = computed({
  get: () => Number(text('page')) || 1,
  set: (value: number) => setFilter({ page: String(value) }),
})
const pageSize = computed({
  get: () => (PAGE_SIZES.includes(Number(text('page_size'))) ? Number(text('page_size')) : 25),
  set: (value: number) => setFilter({ page_size: value === 25 ? '' : String(value) }),
})

function setFilter(changes: LocationQueryRaw) {
  const next: LocationQueryRaw = { ...route.query, ...changes }
  if (!('page' in changes)) delete next.page
  for (const key of Object.keys(next)) if (next[key] === '' || next[key] == null) delete next[key]
  router.replace({ query: next })
}

/** Changing the report keeps the dates; party and status mean something else in another report. */
function chooseReport(next: ReportName) {
  if (next === name.value) return
  const keep: LocationQueryRaw = {}
  if (text('date_from')) keep.date_from = text('date_from')
  if (text('date_to')) keep.date_to = text('date_to')
  if (text('page_size')) keep.page_size = text('page_size')
  router.push({ name: 'reports', params: { name: next }, query: keep })
}

const partyId = computed({
  get: () => query.value.party_id ?? null,
  set: (value: number | null) => setFilter({ party_id: value ? String(value) : '' }),
})
const statusChoices = computed(() => (name.value === 'suspicious' ? CASE_STATUSES : INVOICE_STATUSES))
const partyType = computed(() =>
  name.value === 'sales' ? 'customer' : name.value === 'purchases' ? 'supplier' : undefined,
)
const partyLabel = computed(() =>
  name.value === 'sales' ? 'Customer' : name.value === 'purchases' ? 'Supplier' : 'Party',
)

const hasFilters = computed(() => Object.keys(query.value).length > 0)
const clearFilters = () => router.replace({ query: pageSize.value === 25 ? {} : { page_size: String(pageSize.value) } })

// ---------- loading ----------

const report = ref<Report | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)
// declared before the watch below, which runs at once and clears it
const exportError = ref<string | null>(null)

let requestId = 0
async function load() {
  const id = ++requestId
  loading.value = true
  error.value = null
  exportError.value = null
  // a table of another report must not stay on screen while this one loads
  if (report.value && report.value.name !== name.value) report.value = null
  try {
    const data = await getReport(name.value, query.value, page.value, pageSize.value)
    if (id === requestId) report.value = data
  } catch (e) {
    if (id === requestId) {
      report.value = null
      error.value = e instanceof ApiError ? e.message : 'Could not load the report'
    }
  } finally {
    if (id === requestId) loading.value = false
  }
}
watch([name, query, page, pageSize], load, { immediate: true, deep: true })

// ---------- download and print ----------

const downloading = ref<'csv' | 'xlsx' | null>(null)

async function download(format: 'csv' | 'xlsx') {
  downloading.value = format
  exportError.value = null
  try {
    await downloadReport(name.value, query.value, format)
    toast(`${info.value.label} report downloaded as ${format === 'csv' ? 'CSV' : 'Excel'}.`)
  } catch (e) {
    exportError.value = e instanceof ApiError ? e.message : 'Could not download the report'
  } finally {
    downloading.value = null
  }
}

const printPage = () => window.print()

// ---------- showing cells ----------

function show(kind: CellKind, value: Cell, key: string): string {
  if (value === null || value === '') return '—'
  if (key === 'days_overdue' && value === 0) return '—'
  if (kind === 'money') return money(value)
  if (kind === 'date') return day(String(value))
  if (kind === 'int') return Number(value).toLocaleString('en-IN')
  return String(value)
}
const alignRight = (kind: CellKind) => kind === 'money' || kind === 'int'
/** Columns left out on ordinary screens so the main figures fit; print and the downloads have them. */
const SECONDARY = new Set(['subtotal', 'discount', 'tax', 'kind', 'party_code', 'assignee', 'notes', 'closed_on'])
const secondary = (key: string) => (SECONDARY.has(key) ? 'hidden 2xl:table-cell print:table-cell' : '')
const levelBadge = (level: string) =>
  level === 'High' ? 'badge-red' : level === 'Medium' ? 'badge-amber' : 'badge-neutral'

const figureText = (figure: ReportFigure) =>
  figure.kind === 'money'
    ? moneyWhole(figure.value)
    : figure.kind === 'int'
      ? Number(figure.value).toLocaleString('en-IN')
      : String(figure.value)

/** The rows shown, for the printed header ("Rows 1–25 of 312"). */
const rowRange = computed(() => {
  const section = report.value?.sections[0]
  if (isSummary.value || !section || section.total_rows === 0) return null
  const first = (page.value - 1) * pageSize.value + 1
  const last = Math.min(section.total_rows, first + section.rows.length - 1)
  return `Rows ${first}–${last} of ${section.total_rows}`
})
</script>

<template>
  <section class="report space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-3 print:hidden">
      <h1 class="page-title">Reports</h1>
      <div class="flex flex-wrap gap-2">
        <button
          class="btn btn-secondary"
          :disabled="!report || downloading !== null"
          @click="download('csv')"
        >
          <AppIcon name="download" :size="16" />
          {{ downloading === 'csv' ? 'Preparing…' : 'Download CSV' }}
        </button>
        <button
          class="btn btn-secondary"
          :disabled="!report || downloading !== null"
          @click="download('xlsx')"
        >
          <AppIcon name="download" :size="16" />
          {{ downloading === 'xlsx' ? 'Preparing…' : 'Download Excel' }}
        </button>
        <button class="btn btn-primary" :disabled="!report" @click="printPage">
          <AppIcon name="print" :size="16" /> Print or save as PDF
        </button>
      </div>
    </div>

    <!-- picker and filters -->
    <div class="card print:hidden">
      <div class="space-y-1 border-b border-line px-5 py-4">
        <select
          :value="name"
          aria-label="Report"
          class="input sm:hidden"
          @change="chooseReport(($event.target as HTMLSelectElement).value as ReportName)"
        >
          <option v-for="r in REPORTS" :key="r.name" :value="r.name">{{ r.label }}</option>
        </select>
        <div class="max-sm:hidden">
          <div class="segmented" role="tablist" aria-label="Report">
            <button
              v-for="r in REPORTS"
              :key="r.name"
              role="tab"
              :aria-selected="r.name === name"
              @click="chooseReport(r.name)"
            >
              {{ r.label }}
            </button>
          </div>
        </div>
        <p class="pt-2 text-muted">{{ info.text }}</p>
      </div>

      <div class="flex flex-wrap items-end gap-x-4 gap-y-3 px-5 py-4">
        <div v-if="accepts('date_from')" class="field">
          <label class="field-label" for="r-from">
            {{ isSummary ? 'Period from' : 'Invoice date from' }}
          </label>
          <input
            id="r-from"
            type="date"
            :value="text('date_from')"
            class="input input-auto"
            @change="setFilter({ date_from: ($event.target as HTMLInputElement).value })"
          />
        </div>
        <div v-if="accepts('date_to')" class="field">
          <label class="field-label" for="r-to">to</label>
          <input
            id="r-to"
            type="date"
            :value="text('date_to')"
            class="input input-auto"
            @change="setFilter({ date_to: ($event.target as HTMLInputElement).value })"
          />
        </div>
        <div v-if="accepts('status')" class="field">
          <label class="field-label" for="r-status">Status</label>
          <select
            id="r-status"
            :value="text('status')"
            class="input input-auto"
            @change="setFilter({ status: ($event.target as HTMLSelectElement).value })"
          >
            <option value="">{{ name === 'suspicious' ? 'Any status' : 'All except cancelled' }}</option>
            <option v-for="s in statusChoices" :key="s.value" :value="s.value">{{ s.label }}</option>
          </select>
        </div>
        <div v-if="accepts('overdue')" class="field">
          <label class="field-label" for="r-overdue">Overdue</label>
          <select
            id="r-overdue"
            :value="text('overdue')"
            class="input input-auto"
            @change="setFilter({ overdue: ($event.target as HTMLSelectElement).value })"
          >
            <option value="">Overdue or not</option>
            <option value="true">Overdue only</option>
            <option value="false">Not overdue</option>
          </select>
        </div>
        <div v-if="accepts('level')" class="field">
          <label class="field-label" for="r-level">Risk level</label>
          <select
            id="r-level"
            :value="text('level')"
            class="input input-auto"
            @change="setFilter({ level: ($event.target as HTMLSelectElement).value })"
          >
            <option value="">Any level</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </div>
        <div v-if="accepts('type')" class="field">
          <label class="field-label" for="r-type">Record type</label>
          <select
            id="r-type"
            :value="text('type')"
            class="input input-auto"
            @change="setFilter({ type: ($event.target as HTMLSelectElement).value })"
          >
            <option value="">Invoices and payments</option>
            <option value="invoice">Invoices</option>
            <option value="payment">Payments</option>
          </select>
        </div>
        <div v-if="accepts('party_id')" class="field min-w-64 flex-1">
          <span class="field-label">{{ partyLabel }}</span>
          <PartyFilter :key="name" v-model="partyId" :type="partyType" :label="partyLabel" />
        </div>
        <button v-if="hasFilters" class="btn btn-ghost" @click="clearFilters">
          <AppIcon name="close" :size="16" /> Clear filters
        </button>
      </div>
    </div>

    <ErrorNote v-if="error" :text="error" />
    <ErrorNote v-if="exportError" :text="exportError" class="print:hidden" />
    <PageSkeleton v-if="!report && loading" />

    <article v-if="report" class="space-y-5 transition-opacity" :class="loading ? 'opacity-60' : ''">
      <!-- the heading of the printed page -->
      <header class="hidden print:block">
        <p class="text-muted">{{ report.company }}</p>
        <h1 class="page-title">{{ report.title }}</h1>
        <p class="text-muted">
          As of {{ day(report.as_of) }}
          <template v-for="line in report.filters" :key="line.label">
            · {{ line.label }}: {{ line.value }}
          </template>
          <template v-if="rowRange"> · {{ rowRange }}</template>
        </p>
      </header>

      <!-- headline figures -->
      <div class="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-3 xl:grid-cols-5">
        <div v-for="figure in report.figures" :key="figure.label" class="card figure p-4">
          <p class="text-xs text-muted">{{ figure.label }}</p>
          <p
            class="mt-1 font-display text-lg font-semibold tracking-tight sm:text-xl"
            :title="figure.kind === 'money' ? money(figure.value) : undefined"
          >
            {{ figureText(figure) }}
          </p>
        </div>
      </div>

      <div
        v-for="section in report.sections"
        :key="section.title"
        class="card"
        :class="report.sections.length > 1 ? 'min-w-0' : ''"
      >
        <h2 v-if="report.sections.length > 1" class="card-title p-5 pb-3">{{ section.title }}</h2>
        <div class="table-wrap">
          <table class="table table-hover" :class="report.sections.length === 1 ? 'table-wide' : ''">
            <thead>
              <tr>
                <th
                  v-for="column in section.columns"
                  :key="column.key"
                  :class="[alignRight(column.kind) ? 'num' : '', secondary(column.key)]"
                >
                  {{ column.label }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, index) in section.rows" :key="index">
                <td
                  v-for="(column, at) in section.columns"
                  :key="column.key"
                  :class="[
                    alignRight(column.kind) ? 'num' : '',
                    column.kind === 'date' ? 'whitespace-nowrap' : '',
                    column.key === 'reasons' ? 'min-w-72' : '',
                    column.key === 'ref_code' || column.key === 'record' ? 'ref' : '',
                    column.key === 'invoice_number' ? 'whitespace-nowrap' : '',
                    secondary(column.key),
                  ]"
                >
                  <RouterLink
                    v-if="column.key === 'case' && row[at] !== null"
                    :to="`/investigation/${row[at]}`"
                    class="link"
                  >
                    {{ row[at] }}
                  </RouterLink>
                  <span v-else-if="column.key === 'level' && row[at]" class="badge" :class="levelBadge(String(row[at]))">
                    {{ row[at] }}
                  </span>
                  <template v-else>{{ show(column.kind, row[at], column.key) }}</template>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <EmptyState
          v-if="section.rows.length === 0"
          icon="report"
          :title="isSummary ? 'Nothing in this section' : hasFilters ? 'No records match' : 'Nothing to report yet'"
          :text="
            isSummary
              ? undefined
              : hasFilters
                ? 'Try fewer or different filters.'
                : 'Records appear here once they are added or imported.'
          "
        >
          <button v-if="hasFilters && !isSummary" class="btn btn-secondary" @click="clearFilters">
            Clear filters
          </button>
        </EmptyState>
        <PaginationBar
          v-if="!isSummary && section.total_rows > 0"
          v-model:page="page"
          v-model:page-size="pageSize"
          :total="section.total_rows"
          class="print:hidden"
        />
      </div>

      <ul class="space-y-1 text-muted">
        <li v-for="note in report.notes" :key="note" class="flex gap-2">
          <AppIcon name="info" :size="16" class="mt-0.5 shrink-0" /> {{ note }}
        </li>
        <li v-if="!isSummary" class="flex gap-2 print:hidden">
          <AppIcon name="info" :size="16" class="mt-0.5 shrink-0" />
          The table shows one page and leaves out a few detail columns on narrower screens. The downloads and the printout have every column, and the downloads every row that matches (up to 20,000).
        </li>
      </ul>
    </article>
  </section>
</template>
