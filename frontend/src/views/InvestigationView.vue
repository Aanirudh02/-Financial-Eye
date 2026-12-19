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
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import ErrorNote from '../components/ErrorNote.vue'
import PaginationBar from '../components/PaginationBar.vue'
import SearchInput from '../components/SearchInput.vue'
import SkeletonRows from '../components/SkeletonRows.vue'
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
  <section class="space-y-5">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="page-title">Investigation queue</h1>
        <p class="page-note">
          Flagged invoices and payments, strongest risk first. Open a case to see why it was flagged,
          assign it, add notes and evidence, and close it as resolved or a false alarm.
        </p>
      </div>
      <RouterLink to="/detection" class="btn btn-secondary">
        <AppIcon name="radar" :size="16" /> Detection runs
      </RouterLink>
    </div>

    <ErrorNote v-if="error" :text="error" />

    <div class="card">
      <form
        class="grid grid-cols-2 gap-x-3 gap-y-4 border-b border-line px-5 py-4 lg:grid-cols-4 lg:gap-x-4"
        @submit.prevent
      >
        <label class="field">
          <span class="field-label">Show</span>
          <select v-model="filters.status" class="input">
            <option value="active">Open and in review</option>
            <option value="open">Open</option>
            <option value="in_review">In review</option>
            <option value="resolved">Resolved</option>
            <option value="false_alarm">False alarms</option>
            <option value="all">Everything</option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">Risk</span>
          <select v-model="filters.level" class="input">
            <option value="">Any</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">Assigned to</span>
          <select v-model="filters.assignee" class="input">
            <option value="">Anyone</option>
            <option value="me">Me</option>
            <option value="none">Nobody (unassigned)</option>
            <option v-for="person in assignees" :key="person.id" :value="String(person.id)">
              {{ person.email }}
            </option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">Record</span>
          <select v-model="filters.type" class="input">
            <option value="">Invoices and payments</option>
            <option value="invoice">Invoices</option>
            <option value="payment">Payments</option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">Reason</span>
          <select v-model="filters.code" class="input">
            <option value="">Any reason</option>
            <option v-for="(name, code) in SIGNAL_NAMES" :key="code" :value="code">{{ name }}</option>
          </select>
        </label>
        <div class="field">
          <span class="field-label">Reference</span>
          <SearchInput v-model="filters.q" placeholder="SI-000123, PM-000045" label="Reference" />
        </div>
        <label class="field">
          <span class="field-label">Record date from</span>
          <input v-model="filters.date_from" type="date" class="input" />
        </label>
        <label class="field">
          <span class="field-label">Record date to</span>
          <input v-model="filters.date_to" type="date" class="input" />
        </label>
        <label class="field">
          <span class="field-label">Order by</span>
          <select v-model="filters.sort" class="input">
            <option value="-risk_score">Risk, highest first</option>
            <option value="-amount">Amount, largest first</option>
            <option value="-date">Record date, newest first</option>
            <option value="date">Record date, oldest first</option>
          </select>
        </label>
        <div class="flex flex-wrap items-end gap-2 lg:col-span-3">
          <button
            type="button"
            class="btn"
            :class="mine ? 'btn-primary' : 'btn-secondary'"
            :aria-pressed="mine"
            @click="toggleMine"
          >
            Assigned to me
          </button>
          <button v-if="filtered" type="button" class="btn btn-ghost" @click="clearFilters">
            <AppIcon name="close" :size="16" /> Clear filters
          </button>
        </div>
      </form>

      <div class="table-wrap">
        <table class="table table-hover table-wide">
          <thead>
            <tr>
              <th>Risk</th>
              <th>Record</th>
              <th>Party</th>
              <th class="num">Amount</th>
              <th>Main reason</th>
              <th>Status</th>
              <th>Assigned to</th>
            </tr>
          </thead>
          <tbody :class="loading && result ? 'opacity-60' : ''">
            <tr v-for="alert in result?.items" :key="alert.id">
              <td><AlertBadges :level="alert.risk_level" :score="alert.risk_score" /></td>
              <td>
                <RouterLink :to="`/investigation/${alert.id}`" class="link ref">
                  {{ alert.record?.ref_code ?? `Alert ${alert.id}` }}
                </RouterLink>
                <div v-if="alert.record" class="text-xs whitespace-nowrap text-muted">
                  {{ alert.record.kind }} · {{ day(alert.record.date) }}
                </div>
              </td>
              <td>{{ alert.record?.party.name ?? '—' }}</td>
              <td class="num font-medium">{{ alert.record ? money(alert.record.amount) : '—' }}</td>
              <td class="max-w-sm min-w-56">
                {{ alert.reasons[0]?.message ?? '—' }}
                <span v-if="alert.reasons.length > 1" class="text-xs text-muted">
                  +{{ alert.reasons.length - 1 }} more
                </span>
              </td>
              <td>
                <AlertBadges :status="alert.status" />
                <div v-if="!alert.is_active" class="mt-1 text-xs text-muted">no longer flagged</div>
              </td>
              <td>{{ alert.assignee?.email ?? '—' }}</td>
            </tr>
            <SkeletonRows v-if="!result && loading" :columns="7" />
          </tbody>
        </table>
      </div>
      <EmptyState
        v-if="result && result.items.length === 0"
        icon="shield"
        :title="filtered ? 'No cases match these filters' : 'No cases in the queue'"
        :text="filtered ? undefined : 'Run detection to check the records for anything unusual.'"
      >
        <button v-if="filtered" class="btn btn-secondary" @click="clearFilters">Clear filters</button>
        <RouterLink v-else to="/detection" class="btn btn-primary">Go to detection</RouterLink>
      </EmptyState>
      <PaginationBar
        v-if="result && result.total > 0"
        v-model:page="page"
        v-model:page-size="filters.page_size"
        :total="result.total"
      />
    </div>
  </section>
</template>
