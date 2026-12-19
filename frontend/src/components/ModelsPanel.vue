<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ApiError } from '../api/client'
import {
  activateModel,
  getModels,
  MODEL_NAMES,
  SIGNAL_NAMES,
  switchOffModel,
  type DetectionRun,
  type DetectionModels,
  type ModelVersion,
} from '../api/detection'
import { day, when } from '../format'
import { askConfirm, toast } from '../ui/feedback'
import AppIcon from './AppIcon.vue'
import ErrorNote from './ErrorNote.vue'
import PageSkeleton from './PageSkeleton.vue'

const props = defineProps<{
  canManage: boolean
  /** A run is working or starting: learning has to wait. */
  busy: boolean
  /** The newest finished run; the figures are loaded again when it changes. */
  lastRun: DetectionRun | null
}>()
const emit = defineEmits<{ train: [] }>()

const models = ref<DetectionModels | null>(null)
const error = ref<string | null>(null)

async function load() {
  try {
    models.value = await getModels()
    error.value = null
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not load the models'
  }
}
onMounted(load)
watch(() => props.lastRun?.id, load)

const inUse = (kind: ModelVersion['kind']) =>
  models.value?.versions.find((v) => v.kind === kind && v.status === 'active') ?? null
const ranking = computed(() => inUse('supervised'))
const weights = computed(() => inUse('aggregator'))
const candidates = computed(() => models.value?.versions.filter((v) => v.status === 'candidate') ?? [])

const progress = computed(() => {
  const cases = models.value?.cases
  if (!cases) return []
  return [
    { label: 'Closed cases', have: cases.closed, need: cases.needed },
    { label: 'Real problems', have: cases.real, need: cases.needed_real },
    { label: 'False alarms', have: cases.false_alarm, need: cases.needed_false_alarm },
  ]
})
const enough = computed(() => progress.value.every((p) => p.have >= p.need))
const share = (have: number, need: number) => `${Math.min(100, (have / need) * 100)}%`

/** What the last learning run did, when the newest finished run was one. */
const lastTraining = computed(() =>
  Object.entries(props.lastRun?.summary?.training ?? {}).map(([kind, result]) => ({
    kind: MODEL_NAMES[kind as ModelVersion['kind']],
    text: result.version
      ? `version ${result.version} is ready to compare below.`
      : `no new version. ${result.skipped}.`,
  })),
)

const percent = (value: number) => `${Math.round(value * 100)}%`
const changed = (code: string) => {
  const row = models.value!.weights.find((w) => w.code === code)!
  return row.in_use !== row.standard
}
const hasCandidateWeights = computed(() => models.value?.weights.some((w) => w.candidate !== null))

const statusOf = (version: ModelVersion) =>
  ({
    active: { label: 'In use', css: 'badge-teal' },
    candidate: { label: 'Waiting', css: 'badge-amber' },
    retired: { label: version.activated_at ? 'Used before' : 'Not used', css: 'badge-neutral' },
  })[version.status]

function activate(version: ModelVersion) {
  const name = MODEL_NAMES[version.kind].toLowerCase()
  askConfirm({
    title: `Use version ${version.version}?`,
    text: `The ${name} (version ${version.version}) will set the scores from the next detection run. You can go back to the version in use now at any time.`,
    action: 'Use this version',
    fallback: 'Could not switch the version',
    run: async () => {
      await activateModel(version.id)
      toast('Saved. Run detection to score the records with it.')
      await load()
    },
  })
}

function switchOff(version: ModelVersion) {
  askConfirm({
    title: 'Switch the learned model off?',
    text: 'The signal weights will set the scores again from the next detection run. The model is kept and can be switched on again.',
    action: 'Switch off',
    keep: 'Keep it on',
    fallback: 'Could not switch the model off',
    run: async () => {
      await switchOffModel(version.id)
      toast('The learned model is off from the next detection run.')
      await load()
    },
  })
}
</script>

<template>
  <div class="space-y-5">
    <ErrorNote v-if="error" :text="error" />
    <PageSkeleton v-if="!models && !error" />

    <template v-if="models">
      <div class="grid items-start gap-4 lg:grid-cols-2">
        <div class="card p-5">
          <h2 class="card-title">What sets the score</h2>
          <p v-if="ranking" class="mt-1 text-ink2">
            <span class="font-medium text-ink">A model learned from this company's closed cases</span>
            (version {{ ranking.version }}). It ranks each flagged record by how much it resembles
            cases your reviewers confirmed.
          </p>
          <p v-else class="mt-1 text-ink2">
            <span class="font-medium text-ink">Signal weights</span>
            <template v-if="weights"> (version {{ weights.version }})</template>. Each reason has a
            weight: how often it was a real problem. Several reasons on one record add up to a
            higher score.
          </p>
          <p class="mt-3 text-muted">
            Rules and detectors decide what is flagged; neither weights nor the learned model can
            hide a flagged record, they only change its place in the queue. Nothing is learned from,
            or shared with, another company.
          </p>
        </div>

        <div class="card p-5">
          <div class="flex flex-wrap items-start justify-between gap-2">
            <h2 class="card-title">Learning from reviews</h2>
            <button
              v-if="canManage"
              class="btn btn-secondary"
              :disabled="busy || models.cases.closed === 0"
              @click="emit('train')"
            >
              <AppIcon name="spark" :size="16" />
              {{ busy ? 'Running…' : 'Learn from reviews' }}
            </button>
          </div>
          <p class="mt-2 text-muted">
            Closing a case as resolved or as a false alarm teaches the score. A weight starts to
            change after 20 closed cases with that reason; a learned model needs all three below.
          </p>
          <dl class="mt-4 space-y-3">
            <div v-for="item in progress" :key="item.label">
              <div class="flex items-baseline justify-between gap-3">
                <dt>{{ item.label }}</dt>
                <dd class="tabular-nums">
                  <span class="font-medium">{{ item.have }}</span>
                  <span class="text-muted"> of {{ item.need }}</span>
                </dd>
              </div>
              <div class="mt-1 h-2 rounded-full bg-neutral-soft">
                <div
                  class="h-2 rounded-full bg-brand"
                  :style="{ width: share(item.have, item.need) }"
                />
              </div>
            </div>
          </dl>
          <p v-if="!enough" class="mt-3 text-xs text-muted">
            Until then, rules, the statistical check and the signal weights do the work.
          </p>
          <div v-if="lastTraining.length" class="mt-4 border-t border-line pt-3">
            <p class="font-medium">Last time (run #{{ lastRun!.id }})</p>
            <p v-for="item in lastTraining" :key="item.kind" class="text-ink2">
              {{ item.kind }}: {{ item.text }}
            </p>
          </div>
        </div>
      </div>

      <div v-for="version in candidates" :key="version.id" class="card p-5">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 class="card-title">
              New version waiting: {{ MODEL_NAMES[version.kind].toLowerCase() }}
              {{ version.version }}
            </h2>
            <p v-if="version.metrics" class="text-muted">
              Learned from {{ version.metrics.cases }} closed cases ({{ version.metrics.cases_real }}
              real), then compared with the version in use on {{ version.metrics.checked_on }} newer
              cases it had not seen.
            </p>
          </div>
          <button v-if="canManage && version.can_activate" class="btn btn-primary" @click="activate(version)">
            Use this version
          </button>
        </div>
        <template v-if="version.metrics">
          <div class="table-wrap mt-3">
            <table class="table table-compact table-flush">
              <thead>
                <tr>
                  <th>On the newer cases</th>
                  <th class="num">New version</th>
                  <th class="num">In use then</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Real problems among its top {{ version.metrics.k }}</td>
                  <td class="num font-medium">{{ percent(version.metrics.new.precision_at_k) }}</td>
                  <td class="num">{{ percent(version.metrics.current.precision_at_k) }}</td>
                </tr>
                <tr>
                  <td>
                    Ranking quality
                    <span class="block text-xs text-muted">
                      PR-AUC, 1 is perfect; the likely range in brackets
                    </span>
                  </td>
                  <td
                    v-for="side in [version.metrics.new, version.metrics.current]"
                    :key="side === version.metrics.new ? 'new' : 'current'"
                    class="num"
                  >
                    {{ side.pr_auc.toFixed(2) }}
                    <span class="block text-xs text-muted">
                      ({{ side.pr_auc_range[0].toFixed(2) }}–{{ side.pr_auc_range[1].toFixed(2) }})
                    </span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-if="!version.metrics.not_worse" class="mt-3 text-ink2">
            It found fewer real problems at the top of the queue than the version in use, so it
            cannot be switched on.
          </p>
          <p v-else-if="!canManage" class="mt-3 text-muted">
            A company administrator can switch it on.
          </p>
        </template>
      </div>

      <div class="card">
        <div class="p-5 pb-3">
          <h2 class="card-title">Signal weights</h2>
          <p class="text-muted">
            The score, from 0 to 100, that a reason gives on its own. A few reasons vary around it,
            for example with how unusual the record is.
          </p>
        </div>
        <div class="table-wrap">
          <table class="table table-compact">
            <thead>
              <tr>
                <th>Reason</th>
                <th class="num">Weight in use</th>
                <th class="num">Standard</th>
                <th v-if="hasCandidateWeights" class="num">Waiting version</th>
                <th class="num">Closed cases</th>
                <th class="num">Real problems</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in models.weights" :key="row.code">
                <td class="min-w-52">{{ SIGNAL_NAMES[row.code] ?? row.code }}</td>
                <td class="num" :class="changed(row.code) ? 'font-semibold' : ''">
                  {{ row.in_use }}
                </td>
                <td class="num text-muted">{{ row.standard }}</td>
                <td v-if="hasCandidateWeights" class="num">{{ row.candidate ?? '—' }}</td>
                <td class="num">{{ row.closed || '—' }}</td>
                <td class="num">
                  {{ row.closed ? `${row.real} (${percent(row.real / row.closed)})` : '—' }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="models.versions.length" class="card">
        <div class="p-5 pb-3">
          <h2 class="card-title">Versions</h2>
          <p class="text-muted">
            Every version is kept, so a past run can be traced to what it used.
          </p>
        </div>
        <div class="table-wrap">
          <table class="table">
            <thead>
              <tr>
                <th>Part</th>
                <th class="num">Version</th>
                <th>Status</th>
                <th>Created</th>
                <th>Learned from</th>
                <th><span class="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="version in models.versions" :key="version.id">
                <td class="min-w-40">{{ MODEL_NAMES[version.kind] }}</td>
                <td class="num">{{ version.version }}</td>
                <td>
                  <span class="badge badge-dot" :class="statusOf(version).css">
                    {{ statusOf(version).label }}
                  </span>
                </td>
                <td class="whitespace-nowrap">{{ when(version.trained_at) }}</td>
                <td class="whitespace-nowrap">
                  <template v-if="version.metrics && version.train_from && version.train_to">
                    {{ version.metrics.cases }} cases closed
                    <span class="block text-xs text-muted">
                      {{ day(version.train_from.slice(0, 10)) }} to
                      {{ day(version.train_to.slice(0, 10)) }}
                    </span>
                  </template>
                  <span v-else class="text-muted">
                    {{ version.kind === 'aggregator' ? 'Standard weights' : 'Fitted in every run' }}
                  </span>
                </td>
                <td class="text-right">
                  <button
                    v-if="canManage && version.kind === 'supervised' && version.status === 'active'"
                    class="btn btn-secondary"
                    @click="switchOff(version)"
                  >
                    Switch off
                  </button>
                  <button
                    v-else-if="canManage && version.can_activate"
                    class="btn btn-secondary"
                    @click="activate(version)"
                  >
                    {{ version.activated_at ? 'Use again' : 'Use' }}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>
  </div>
</template>
