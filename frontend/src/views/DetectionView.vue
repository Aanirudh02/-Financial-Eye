<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { ApiError, type Page } from '../api/client'
import { getRun, listRuns, SIGNAL_NAMES, startRun, type DetectionRun } from '../api/detection'
import PagerBar from '../components/PagerBar.vue'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()

const runs = ref<Page<DetectionRun> | null>(null)
const page = ref(1)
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
    runs.value = await listRuns(page.value)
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

async function run() {
  starting.value = true
  error.value = null
  try {
    await startRun()
    page.value = 1
    await load()
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not start detection'
  } finally {
    starting.value = false
  }
}

function changePage(value: number) {
  page.value = value
  load()
}

onMounted(load)
onBeforeUnmount(() => clearTimeout(pollTimer))

const when = (value: string) =>
  new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(value),
  )
function duration(run: DetectionRun): string {
  if (!run.finished_at) return '—'
  const seconds = (new Date(run.finished_at).getTime() - new Date(run.started_at).getTime()) / 1000
  return `${seconds.toFixed(1)} s`
}

const levelStyles = {
  high: 'bg-red-100 text-red-800',
  medium: 'bg-amber-100 text-amber-900',
  low: 'bg-slate-100 text-slate-700',
} as const
const statusStyles = {
  running: 'bg-sky-100 text-sky-900',
  done: 'bg-green-100 text-green-800',
  failed: 'bg-red-100 text-red-800',
} as const

const sortedSignals = computed(() =>
  Object.entries(lastFinished.value?.summary?.signals_by_code ?? {}).sort((a, b) => b[1] - a[1]),
)
</script>

<template>
  <section class="space-y-6">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h2 class="text-lg font-medium">Detection</h2>
      <button
        v-if="auth.canWrite"
        :disabled="starting || running"
        class="rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
        @click="run"
      >
        {{ running ? 'Running…' : starting ? 'Starting…' : 'Run detection' }}
      </button>
    </div>
    <p class="max-w-3xl text-sm text-slate-600">
      Detection checks every invoice and payment with rules (duplicates, unusual amounts, bursts of
      activity, new parties with large invoices, unusual discounts and prices) and with a
      machine-learning model that spots unusual combinations. Each flagged record gets a score from
      0 to 100. The score sets the order of review; it is not the chance that something is fraud.
    </p>
    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <div
      v-if="latest && latest.status !== 'done'"
      class="rounded-lg border p-4 text-sm"
      :class="latest.status === 'running' ? 'border-sky-200 bg-sky-50' : 'border-red-200 bg-red-50'"
      role="status"
    >
      <template v-if="latest.status === 'running'">
        Run #{{ latest.id }} is working, started {{ when(latest.started_at) }}. This page updates
        when it finishes.
      </template>
      <template v-else>Run #{{ latest.id }} failed: {{ latest.error }}</template>
    </div>

    <div v-if="lastFinished?.summary" class="grid gap-4 lg:grid-cols-[1fr_2fr]">
      <div class="rounded-lg border border-slate-200 bg-white p-4">
        <h3 class="font-medium">Latest results</h3>
        <p class="text-sm text-slate-500">
          Run #{{ lastFinished.id }}, {{ when(lastFinished.started_at) }}
        </p>
        <p class="mt-3 text-sm">
          {{ lastFinished.records_scored.toLocaleString('en-IN') }} records checked,
          <span class="font-medium">{{ lastFinished.alerts_raised }} flagged</span>
        </p>
        <dl class="mt-3 grid grid-cols-3 gap-2 text-center text-sm">
          <div
            v-for="level in ['high', 'medium', 'low'] as const"
            :key="level"
            class="rounded p-2"
            :class="levelStyles[level]"
          >
            <dt class="capitalize">{{ level }}</dt>
            <dd class="text-lg font-semibold tabular-nums">
              {{ lastFinished.summary.by_level[level] }}
            </dd>
          </div>
        </dl>
        <RouterLink to="/investigation" class="mt-3 inline-block text-sm underline">
          Open the investigation queue
        </RouterLink>
      </div>
      <div class="rounded-lg border border-slate-200 bg-white p-4">
        <h3 class="font-medium">Reasons found</h3>
        <p class="text-sm text-slate-500">One record can have several reasons.</p>
        <table class="mt-3 w-full text-left text-sm tabular-nums">
          <tbody>
            <tr v-for="[code, count] in sortedSignals" :key="code" class="border-t border-slate-100">
              <td class="py-1.5">{{ SIGNAL_NAMES[code] ?? code }}</td>
              <td class="py-1.5 font-mono text-xs text-slate-500">{{ code }}</td>
              <td class="py-1.5 text-right">{{ count }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <p v-else-if="runs && runs.total === 0" class="text-sm text-slate-500">
      Detection has not been run yet.
    </p>

    <div v-if="runs && runs.total > 0" class="space-y-3">
      <h3 class="font-medium">Run history</h3>
      <div class="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table class="w-full text-left text-sm">
          <thead class="border-b border-slate-200 bg-slate-50 text-slate-600">
            <tr>
              <th class="px-4 py-2 font-medium">Run</th>
              <th class="px-4 py-2 font-medium">Started</th>
              <th class="px-4 py-2 font-medium">Status</th>
              <th class="px-4 py-2 text-right font-medium">Records</th>
              <th class="px-4 py-2 text-right font-medium">Flagged</th>
              <th class="px-4 py-2 text-right font-medium">High / Medium / Low</th>
              <th class="px-4 py-2 text-right font-medium">Took</th>
            </tr>
          </thead>
          <tbody class="tabular-nums">
            <tr v-for="item in runs.items" :key="item.id" class="border-b border-slate-100 last:border-0">
              <td class="px-4 py-2">#{{ item.id }}</td>
              <td class="px-4 py-2 whitespace-nowrap">{{ when(item.started_at) }}</td>
              <td class="px-4 py-2">
                <span class="rounded px-2 py-0.5 text-xs font-medium" :class="statusStyles[item.status]">
                  {{ item.status }}
                </span>
              </td>
              <td class="px-4 py-2 text-right">{{ item.records_scored.toLocaleString('en-IN') }}</td>
              <td class="px-4 py-2 text-right">{{ item.alerts_raised }}</td>
              <td class="px-4 py-2 text-right">
                <template v-if="item.summary">
                  {{ item.summary.by_level.high }} / {{ item.summary.by_level.medium }} /
                  {{ item.summary.by_level.low }}
                </template>
                <template v-else>—</template>
              </td>
              <td class="px-4 py-2 text-right">{{ duration(item) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <PagerBar
        :model-value="page"
        :total="runs.total"
        :page-size="10"
        :noun="['run', 'runs']"
        @update:model-value="changePage"
      />
    </div>
  </section>
</template>
