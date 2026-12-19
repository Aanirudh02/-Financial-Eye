<script setup lang="ts">
import PageSkeleton from '../components/PageSkeleton.vue'
import EmptyState from '../components/EmptyState.vue'
import AppIcon from '../components/AppIcon.vue'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import ErrorNote from '../components/ErrorNote.vue'
import { ApiError, type Page } from '../api/client'
import {
  getRun,
  listRuns,
  SIGNAL_NAMES,
  startRun,
  trainModels,
  type DetectionRun,
} from '../api/detection'
import ApprovalLimitsCard from '../components/ApprovalLimitsCard.vue'
import ModelsPanel from '../components/ModelsPanel.vue'
import PaginationBar from '../components/PaginationBar.vue'
import { when } from '../format'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const tabs = [
  { value: 'runs', label: 'Runs' },
  { value: 'models', label: 'Models' },
] as const
/** In the address, so a reload or a shared link opens the same tab. */
const tab = computed(() => (route.query.tab === 'models' ? 'models' : 'runs'))
const openTab = (value: 'runs' | 'models') =>
  router.replace({ query: value === 'models' ? { tab: value } : {} })

const runs = ref<Page<DetectionRun> | null>(null)
const page = ref(1)
const pageSize = ref(10)
const error = ref<string | null>(null)
const starting = ref(false)
let pollTimer: ReturnType<typeof setTimeout> | undefined

const latest = computed(() => (page.value === 1 ? runs.value?.items[0] : undefined) ?? null)
const lastFinished = computed(
  () => runs.value?.items.find((run) => run.status === 'done') ?? null,
)
const running = computed(() => runs.value?.items.some((run) => run.status === 'running') ?? false)

async function load() {
  try {
    runs.value = await listRuns(page.value, pageSize.value)
    error.value = null
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not load detection runs'
  }
  schedulePoll()
}

/** While a run is working, check on it every two seconds. */
function schedulePoll() {
  clearTimeout(pollTimer)
  const active = runs.value?.items.find((run) => run.status === 'running')
  if (!active) return
  pollTimer = setTimeout(async () => {
    try {
      const fresh = await getRun(active.id)
      if (fresh.status !== 'running') return load()
    } catch {
      // try again on the next tick
    }
    schedulePoll()
  }, 2000)
}

async function run(start = startRun) {
  starting.value = true
  error.value = null
  try {
    await start()
    if (page.value === 1) await load()
    else page.value = 1
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not start detection'
  } finally {
    starting.value = false
  }
}

watch(page, load)
watch(pageSize, () => {
  if (page.value === 1) return load()
  page.value = 1 // the watcher above loads it
})

onMounted(load)
onBeforeUnmount(() => clearTimeout(pollTimer))

function duration(run: DetectionRun): string {
  if (!run.finished_at) return '—'
  const seconds = (new Date(run.finished_at).getTime() - new Date(run.started_at).getTime()) / 1000
  return `${seconds.toFixed(1)} s`
}

const levelStyles = { high: 'badge-red', medium: 'badge-amber', low: 'badge-neutral' } as const
const statusStyles = {
  running: { label: 'Running', css: 'badge-blue' },
  done: { label: 'Finished', css: 'badge-teal' },
  failed: { label: 'Failed', css: 'badge-red' },
} as const

const sortedSignals = computed(() =>
  Object.entries(lastFinished.value?.summary?.signals_by_code ?? {}).sort((a, b) => b[1] - a[1]),
)
const barWidth = (count: number) => `${(count / (sortedSignals.value[0]?.[1] || 1)) * 100}%`
</script>

<template>
  <section class="space-y-5">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="page-title">Detection</h1>
        <p class="page-note">
          Checks every invoice and payment with rules (duplicates, unusual amounts, bursts of
          activity, new parties with large invoices, unusual discounts and prices, amounts just
          under an approval limit, prices above other suppliers, related parties, changes in how a
          party behaves), a statistical check against each party's and item's history, and a
          machine-learning model that spots unusual combinations. Each flagged record gets a score
          from 0 to 100. The score sets the order of review; it is not the chance that something is
          fraud.
        </p>
      </div>
      <button v-if="auth.canWrite" :disabled="starting || running" class="btn btn-primary" @click="run()">
        <AppIcon name="play" :size="16" />
        {{ running ? 'Running…' : starting ? 'Starting…' : 'Run detection' }}
      </button>
    </div>
    <div class="segmented" role="tablist" aria-label="Detection">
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
    <ErrorNote v-if="error" :text="error" />

    <div
      v-if="latest && latest.status !== 'done'"
      class="notice"
      :class="latest.status === 'running' ? 'notice-info' : 'notice-error'"
      role="status"
    >
      <template v-if="latest.status === 'running'">
        Run #{{ latest.id }} is working, started {{ when(latest.started_at) }}. This page updates
        when it finishes.
      </template>
      <template v-else>Run #{{ latest.id }} failed: {{ latest.error }}</template>
    </div>

    <ModelsPanel
      v-if="tab === 'models'"
      :can-manage="auth.role === 'admin'"
      :busy="starting || running"
      :last-run="lastFinished"
      @train="run(trainModels)"
    />
    <template v-else>
    <div v-if="lastFinished?.summary" class="grid items-start gap-4 lg:grid-cols-[1fr_2fr]">
      <div class="card p-5">
        <h2 class="card-title">Latest results</h2>
        <p class="text-muted">
          Run #{{ lastFinished.id }}, {{ when(lastFinished.started_at) }}
        </p>
        <p class="mt-3">
          {{ lastFinished.records_scored.toLocaleString('en-IN') }} records checked,
          <span class="font-medium">{{ lastFinished.alerts_raised }} flagged</span>
        </p>
        <dl class="mt-3 grid grid-cols-3 gap-2 text-center">
          <div
            v-for="level in ['high', 'medium', 'low'] as const"
            :key="level"
            class="rounded-xl py-3"
            :class="levelStyles[level]"
          >
            <dt class="capitalize">{{ level }}</dt>
            <dd class="font-display text-2xl font-semibold">
              {{ lastFinished.summary.by_level[level] }}
            </dd>
          </div>
        </dl>
        <RouterLink to="/investigation" class="btn btn-secondary mt-4">
          Open the investigation queue
        </RouterLink>
      </div>
      <div class="card p-5">
        <h2 class="card-title">Reasons found</h2>
        <p class="text-muted">One record can have several reasons.</p>
        <table class="table table-compact table-flush">
          <tbody>
            <tr v-for="[code, count] in sortedSignals" :key="code">
              <td>
                {{ SIGNAL_NAMES[code] ?? code }}
                <span class="block font-mono text-xs text-muted">{{ code }}</span>
              </td>
              <td class="w-1/3">
                <div class="h-2 rounded-full bg-brand" :style="{ width: barWidth(count) }" />
              </td>
              <td class="num">{{ count }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <div v-else-if="runs && runs.total === 0" class="card">
      <EmptyState
        icon="radar"
        title="Detection has not been run yet"
        text="Import or enter some records, then run it to see what stands out."
      />
    </div>
    <PageSkeleton v-else-if="!runs && !error" />

    <ApprovalLimitsCard :can-edit="auth.role === 'admin'" />

    <div v-if="runs && runs.total > 0" class="card">
      <h2 class="card-title p-5 pb-3">Run history</h2>
      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>Run</th>
              <th>Started</th>
              <th>Status</th>
              <th class="num">Records</th>
              <th class="num">Flagged</th>
              <th class="num">High / Medium / Low</th>
              <th class="num">Took</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in runs.items" :key="item.id">
              <td>#{{ item.id }}</td>
              <td class="whitespace-nowrap">{{ when(item.started_at) }}</td>
              <td>
                <span class="badge badge-dot" :class="statusStyles[item.status].css">
                  {{ statusStyles[item.status].label }}
                </span>
              </td>
              <td class="num">{{ item.records_scored.toLocaleString('en-IN') }}</td>
              <td class="num">{{ item.alerts_raised }}</td>
              <td class="num">
                <template v-if="item.summary">
                  {{ item.summary.by_level.high }} / {{ item.summary.by_level.medium }} /
                  {{ item.summary.by_level.low }}
                </template>
                <template v-else>—</template>
              </td>
              <td class="num">{{ duration(item) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <PaginationBar v-model:page="page" v-model:page-size="pageSize" :total="runs.total" />
    </div>
    </template>
  </section>
</template>
