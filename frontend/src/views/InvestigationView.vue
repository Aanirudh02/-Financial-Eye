<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import {
  listAlerts,
  listAssignees,
  type AlertQuery,
  type AlertStatus,
  type AlertSummary,
  type Assignee,
} from '../api/alerts'
import { ApiError, type Page } from '../api/client'
import { SIGNAL_NAMES } from '../api/detection'
import AlertBadges from '../components/AlertBadges.vue'
import PaginationBar from '../components/PaginationBar.vue'
import { day, money } from '../format'

const route = useRoute()
const router = useRouter()

// "active" is the working queue: cases nobody has closed
const STATUS_CHOICES: Record<string, AlertStatus[] | undefined> = {
  active: ['open', 'in_review'],
  open: ['open'],
  in_review: ['in_review'],
  resolved: ['resolved'],
  false_alarm: ['false_alarm'],
  all: undefined,
}

const DEFAULTS = {
  status: 'active',
  level: '',
  assignee: '',
  type: '',
  code: '',
  q: '',
  date_from: '',
  date_to: '',
  sort: '-risk_score',
  page_size: 25,
}

const filters = reactive({ ...DEFAULTS })
const page = ref(1)
const result = ref<Page<AlertSummary> | null>(null)
const assignees = ref<Assignee[]>([])
const error = ref<string | null>(null)
const loading = ref(false)

// the address keeps the filters, so Back from a case returns to the same list
function readAddress() {
  for (const key of Object.keys(DEFAULTS) as (keyof typeof DEFAULTS)[]) {
    const value = route.query[key]
    if (typeof value === 'string' && value !== '') {
      ;(filters as Record<string, string | number>)[key] =
        key === 'page_size' ? Number(value) || DEFAULTS.page_size : value
    }
  }
  page.value = Number(route.query.page) || 1
}

function writeAddress() {
  const query: Record<string, string> = {}
  for (const key of Object.keys(DEFAULTS) as (keyof typeof DEFAULTS)[]) {
    if (filters[key] !== DEFAULTS[key]) query[key] = String(filters[key])
  }
  if (page.value > 1) query.page = String(page.value)
  router.replace({ query })
}

const query = computed<AlertQuery>(() => ({
  status: STATUS_CHOICES[filters.status],
  level: filters.level ? [filters.level as 'high' | 'medium' | 'low'] : undefined,
  assignee: filters.assignee || undefined,
  type: (filters.type || undefined) as AlertQuery['type'],
  code: filters.code || undefined,
  q: filters.q.trim() || undefined,
  date_from: filters.date_from || undefined,
  date_to: filters.date_to || undefined,
  sort: filters.sort,
  page: page.value,
  page_size: filters.page_size,
}))

let latest = 0
async function load() {
  const ticket = ++latest
  loading.value = true
  try {
    const data = await listAlerts(query.value)
    if (ticket !== latest) return // a newer request is on its way
    result.value = data
    error.value = null
  } catch (e) {
    if (ticket !== latest) return
    error.value = e instanceof ApiError ? e.message : 'Could not load the queue'
  } finally {
    if (ticket === latest) loading.value = false
  }
}

// a changed filter goes back to the first page; a page change keeps the filters
readAddress() // before the watchers start, so reading the address does not look like a change
let searchTimer: ReturnType<typeof setTimeout> | undefined
watch(
  () => ({ ...filters }),
  (now, before) => {
    clearTimeout(searchTimer)
    page.value = 1
    // typing waits a moment; the other filters apply at once
    searchTimer = setTimeout(
      () => {
        writeAddress()
        load()
      },
      now.q !== before.q ? 300 : 0,
    )
  },
)
watch(page, () => {
  writeAddress()
  load()
})

onMounted(async () => {
  load()
  try {
    assignees.value = await listAssignees()
  } catch {
    // the filter just offers fewer choices
  }
})

const mine = computed(() => filters.assignee === 'me')
function toggleMine() {
  filters.assignee = mine.value ? '' : 'me'
}
function clearFilters() {
  Object.assign(filters, { ...DEFAULTS, page_size: filters.page_size })
}
const filtered = computed(() =>
  (Object.keys(DEFAULTS) as (keyof typeof DEFAULTS)[]).some(
    (key) => key !== 'page_size' && key !== 'sort' && filters[key] !== DEFAULTS[key],
  ),
)
</script>

<template>
  <section class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h2 class="text-lg font-medium">Investigation queue</h2>
      <RouterLink to="/detection" class="text-sm underline">Detection runs</RouterLink>
    </div>
    <p class="max-w-3xl text-sm text-slate-600">
      Flagged invoices and payments, strongest risk first. Open a case to see why it was flagged,
      assign it, add notes and evidence, and close it as resolved or a false alarm.
    </p>

    <form
      class="grid gap-3 rounded-lg border border-slate-200 bg-white p-4 text-sm sm:grid-cols-2 lg:grid-cols-4"
      @submit.prevent
    >
      <label class="flex flex-col gap-1">
        <span class="text-slate-600">Show</span>
        <select v-model="filters.status" class="rounded border border-slate-300 bg-white px-2 py-1.5">
          <option value="active">Open and in review</option>
          <option value="open">Open</option>
          <option value="in_review">In review</option>
          <option value="resolved">Resolved</option>
          <option value="false_alarm">False alarms</option>
          <option value="all">Everything</option>
        </select>
      </label>
      <label class="flex flex-col gap-1">
        <span class="text-slate-600">Risk</span>
        <select v-model="filters.level" class="rounded border border-slate-300 bg-white px-2 py-1.5">
          <option value="">Any</option>
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
        </select>
      </label>
      <label class="flex flex-col gap-1">
        <span class="text-slate-600">Assigned to</span>
        <select
          v-model="filters.assignee"
          class="rounded border border-slate-300 bg-white px-2 py-1.5"
        >
          <option value="">Anyone</option>
          <option value="me">Me</option>
          <option value="none">Nobody (unassigned)</option>
          <option v-for="person in assignees" :key="person.id" :value="String(person.id)">
            {{ person.email }}
          </option>
        </select>
      </label>
      <label class="flex flex-col gap-1">
        <span class="text-slate-600">Record</span>
        <select v-model="filters.type" class="rounded border border-slate-300 bg-white px-2 py-1.5">
          <option value="">Invoices and payments</option>
          <option value="invoice">Invoices</option>
          <option value="payment">Payments</option>
        </select>
      </label>
      <label class="flex flex-col gap-1 lg:col-span-2">
        <span class="text-slate-600">Reason</span>
        <select v-model="filters.code" class="rounded border border-slate-300 bg-white px-2 py-1.5">
          <option value="">Any reason</option>
          <option v-for="(name, code) in SIGNAL_NAMES" :key="code" :value="code">{{ name }}</option>
        </select>
      </label>
      <label class="flex flex-col gap-1">
        <span class="text-slate-600">Record date from</span>
        <input
          v-model="filters.date_from"
          type="date"
          class="rounded border border-slate-300 px-2 py-1.5"
        />
      </label>
      <label class="flex flex-col gap-1">
        <span class="text-slate-600">to</span>
        <input
          v-model="filters.date_to"
          type="date"
          class="rounded border border-slate-300 px-2 py-1.5"
        />
      </label>
      <label class="flex flex-col gap-1 lg:col-span-2">
        <span class="text-slate-600">Reference</span>
        <input
          v-model="filters.q"
          type="search"
          placeholder="SI-000123, PM-000045…"
          maxlength="64"
          class="rounded border border-slate-300 px-2 py-1.5"
        />
      </label>
      <label class="flex flex-col gap-1">
        <span class="text-slate-600">Order by</span>
        <select v-model="filters.sort" class="rounded border border-slate-300 bg-white px-2 py-1.5">
          <option value="-risk_score">Risk, highest first</option>
          <option value="-amount">Amount, largest first</option>
          <option value="-date">Record date, newest first</option>
          <option value="date">Record date, oldest first</option>
        </select>
      </label>
      <div class="flex items-end gap-2">
        <button
          type="button"
          class="rounded border px-3 py-1.5"
          :class="
            mine ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-300 hover:bg-slate-50'
          "
          :aria-pressed="mine"
          @click="toggleMine"
        >
          Assigned to me
        </button>
        <button
          v-if="filtered"
          type="button"
          class="px-2 py-1.5 text-slate-600 underline"
          @click="clearFilters"
        >
          Clear
        </button>
      </div>
    </form>

    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <div class="overflow-x-auto rounded-lg border border-slate-200 bg-white">
      <table class="w-full text-left text-sm">
        <thead class="border-b border-slate-200 bg-slate-50 text-slate-600">
          <tr>
            <th class="px-4 py-2 font-medium">Risk</th>
            <th class="px-4 py-2 font-medium">Record</th>
            <th class="px-4 py-2 font-medium">Party</th>
            <th class="px-4 py-2 text-right font-medium">Amount</th>
            <th class="px-4 py-2 font-medium">Main reason</th>
            <th class="px-4 py-2 font-medium">Status</th>
            <th class="px-4 py-2 font-medium">Assigned to</th>
          </tr>
        </thead>
        <tbody :class="loading ? 'opacity-60' : ''">
          <tr
            v-for="alert in result?.items"
            :key="alert.id"
            class="border-b border-slate-100 align-top last:border-0"
          >
            <td class="px-4 py-2">
              <AlertBadges :level="alert.risk_level" :score="alert.risk_score" />
            </td>
            <td class="px-4 py-2">
              <RouterLink :to="`/investigation/${alert.id}`" class="font-mono underline">
                {{ alert.record?.ref_code ?? `Alert ${alert.id}` }}
              </RouterLink>
              <div v-if="alert.record" class="text-xs text-slate-500">
                {{ alert.record.kind }} · {{ day(alert.record.date) }}
              </div>
            </td>
            <td class="px-4 py-2">{{ alert.record?.party.name ?? '—' }}</td>
            <td class="px-4 py-2 text-right tabular-nums">
              {{ alert.record ? money(alert.record.amount) : '—' }}
            </td>
            <td class="max-w-xs px-4 py-2">
              {{ alert.reasons[0]?.message ?? '—' }}
              <span v-if="alert.reasons.length > 1" class="text-xs text-slate-500">
                +{{ alert.reasons.length - 1 }} more
              </span>
            </td>
            <td class="px-4 py-2">
              <AlertBadges :status="alert.status" />
              <div v-if="!alert.is_active" class="mt-1 text-xs text-slate-500">
                no longer flagged
              </div>
            </td>
            <td class="px-4 py-2">{{ alert.assignee?.email ?? '—' }}</td>
          </tr>
          <tr v-if="result && result.items.length === 0">
            <td colspan="7" class="px-4 py-8 text-center text-slate-500">
              {{ filtered ? 'No cases match these filters.' : 'No cases in the queue.' }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <PaginationBar
      v-if="result"
      v-model:page="page"
      v-model:page-size="filters.page_size"
      :total="result.total"
    />
  </section>
</template>
