<script setup lang="ts">
import PageSkeleton from '../components/PageSkeleton.vue'
import AppIcon from '../components/AppIcon.vue'
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import {
  addNote,
  downloadAttachment,
  getAlert,
  listAssignees,
  OUTCOME_NAMES,
  updateAlert,
  uploadAttachment,
  type Alert,
  type AlertChange,
  type AlertOutcome,
  type Assignee,
} from '../api/alerts'
import { explainAlert, type AiResult } from '../api/ai'
import ErrorNote from '../components/ErrorNote.vue'
import { ApiError } from '../api/client'
import { LEARNED_CODE, SIGNAL_NAMES } from '../api/detection'
import AiText from '../components/AiText.vue'
import AlertBadges from '../components/AlertBadges.vue'
import { day, money, when } from '../format'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const alert = ref<Alert | null>(null)
const assignees = ref<Assignee[]>([])
const error = ref<string | null>(null)
const busy = ref(false)

const assignTo = ref('')
const outcome = ref<AlertOutcome | ''>('')
const resolveNote = ref('')
const falseAlarmReason = ref('')
const noteText = ref('')

const id = computed(() => Number(route.params.id))
const closed = computed(
  () => alert.value?.status === 'resolved' || alert.value?.status === 'false_alarm',
)
const recordLink = computed(() => {
  const record = alert.value?.record
  if (!record) return null
  return `/${record.entity_type === 'invoice' ? 'invoices' : 'payments'}/${record.id}`
})

async function load() {
  error.value = null
  try {
    alert.value = await getAlert(id.value)
    assignTo.value = alert.value.assignee ? String(alert.value.assignee.id) : ''
  } catch (e) {
    alert.value = null
    error.value = e instanceof ApiError ? e.message : 'Could not load the case'
  }
}
watch(id, load, { immediate: true })
watch(
  () => alert.value?.can_edit,
  async (canEdit) => {
    if (canEdit && assignees.value.length === 0) {
      try {
        assignees.value = await listAssignees()
      } catch {
        // assigning to yourself still works
      }
    }
  },
)

/** Runs one action; the server answers with the whole updated case. */
async function act(action: () => Promise<unknown>) {
  busy.value = true
  error.value = null
  try {
    await action()
    return true
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'The change was not saved'
    return false
  } finally {
    busy.value = false
  }
}

async function change(body: AlertChange) {
  return act(async () => {
    alert.value = await updateAlert(id.value, body)
    assignTo.value = alert.value.assignee ? String(alert.value.assignee.id) : ''
  })
}

const assign = () => change({ assigned_to: assignTo.value ? Number(assignTo.value) : null })
const assignToMe = () => change({ assigned_to: auth.user?.id ?? null })
const startReview = () => change({ status: 'in_review' })
const backToQueue = () => change({ status: 'open' })
const reopen = () => change({ status: 'in_review' })

async function resolve() {
  if (!outcome.value) return
  const done = await change({
    status: 'resolved',
    outcome: outcome.value,
    note: resolveNote.value.trim() || undefined,
  })
  if (done) {
    outcome.value = ''
    resolveNote.value = ''
  }
}

async function markFalseAlarm() {
  const done = await change({ status: 'false_alarm', note: falseAlarmReason.value.trim() })
  if (done) falseAlarmReason.value = ''
}

async function saveNote() {
  const text = noteText.value.trim()
  if (!text) return
  if (await act(() => addNote(id.value, text))) {
    noteText.value = ''
    alert.value = await getAlert(id.value)
  }
}

async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  if (await act(() => uploadAttachment(id.value, file))) alert.value = await getAlert(id.value)
  input.value = ''
}

const download = (attachmentId: number) => act(() => downloadAttachment(id.value, attachmentId))

// the explanation: the cached one comes with the case; a new one is asked for on request
const explanation = ref<AiResult | null>(null)
const explaining = ref(false)
const explainError = ref<string | null>(null)
// After a reload: the server's cached text wins; another case or a new status (the server then
// clears its cache) clears what is shown; otherwise a standard text already shown stays.
watch(alert, (value, old) => {
  if (value?.explanation) explanation.value = value.explanation
  else if (!value || value.id !== old?.id || value.status !== old?.status) explanation.value = null
})

async function explain(refresh: boolean) {
  explaining.value = true
  explainError.value = null
  try {
    explanation.value = await explainAlert(id.value, refresh)
  } catch (e) {
    explainError.value = e instanceof ApiError ? e.message : 'Could not get an explanation'
  } finally {
    explaining.value = false
  }
}

function back() {
  // Back keeps the queue's filters when we came from it
  if (String(window.history.state?.back ?? '').startsWith('/investigation')) router.back()
  else router.push('/investigation')
}

const size = (bytes: number) =>
  bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1048576).toFixed(1)} MB`

const words = (key: string) => key.replaceAll('_', ' ').replace(/\b(\d+)d\b/, 'in $1 days')

/** One evidence value as text. The model's entries come as {value, group_median}. */
function evidenceText(value: unknown): string {
  if (Array.isArray(value)) return value.map(evidenceText).join(', ')
  if (typeof value !== 'object' || value === null) return String(value)
  const entry = value as Record<string, unknown>
  if ('value' in entry && 'group_median' in entry)
    return `${entry.value} (usually ${entry.group_median})`
  return Object.entries(entry)
    .map(([key, inner]) => `${words(key)}: ${evidenceText(inner)}`)
    .join('\n')
}

const reasons = computed(() => alert.value?.signals.filter((s) => s.code !== LEARNED_CODE) ?? [])

/** How the learned model came to the score, when one is in use. */
const ranking = computed(() => {
  const entry = alert.value?.signals.find((s) => s.code === LEARNED_CODE)
  if (!entry) return null
  const influences = (entry.evidence.main_influences ?? []) as {
    feature: string
    effect: 'raises' | 'lowers'
  }[]
  return {
    version: entry.evidence.model_version,
    influences: influences.map(({ feature, effect }) => {
      const code = feature.replace(/^no /, '')
      const name = SIGNAL_NAMES[code]
      if (!name) return { text: feature, effect }
      return { text: feature === code ? name : `Not flagged for: ${name}`, effect }
    }),
  }
})

/** Evidence as readable lines; the related references are shown as links below. */
const evidenceLines = (evidence: Record<string, unknown>): [string, string][] =>
  Object.entries(evidence)
    .filter(([key]) => key !== 'related')
    .map(([key, value]) => [words(key), evidenceText(value)])
</script>

<template>
  <section class="space-y-5">
    <button class="back-link" @click="back">
      <AppIcon name="back" :size="16" /> Investigation queue
    </button>
    <ErrorNote v-if="error" :text="error" />

    <template v-if="alert">
      <div class="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 class="page-title">
            Case {{ alert.id }}
            <span v-if="alert.record" class="font-mono text-xl font-medium text-muted">
              {{ alert.record.ref_code }}
            </span>
          </h1>
          <p class="mt-2 flex flex-wrap items-center gap-2 text-muted">
            <AlertBadges :level="alert.risk_level" :score="alert.risk_score" :status="alert.status" />
            <span v-if="alert.outcome" class="font-medium text-ink2">
              {{ OUTCOME_NAMES[alert.outcome] }}
            </span>
            <span v-if="!alert.is_active">
              · a later detection run no longer flags this record
            </span>
          </p>
        </div>
        <RouterLink :to="`/investigation/${alert.id}/report`" class="btn btn-secondary">
          <AppIcon name="file" :size="16" /> Investigation report
        </RouterLink>
      </div>

      <div class="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(18rem,1fr)]">
        <div class="min-w-0 space-y-4">
        <!-- the record -->
        <div class="card p-5">
          <h2 class="card-title">Flagged record</h2>
          <dl v-if="alert.record" class="facts mt-4 grid grid-cols-2 gap-5 sm:grid-cols-3">
            <div>
              <dt class="text-muted">Record</dt>
              <dd>
                <RouterLink :to="recordLink!" class="link ref">
                  {{ alert.record.ref_code }}
                </RouterLink>
              </dd>
              <dd class="text-muted capitalize">{{ alert.record.kind }}</dd>
            </div>
            <div>
              <dt class="text-muted">
                {{ alert.record.party.party_type === 'customer' ? 'Customer' : 'Supplier' }}
              </dt>
              <dd>
                <RouterLink :to="`/parties/${alert.record.party.id}`" class="link">
                  {{ alert.record.party.name }}
                </RouterLink>
              </dd>
              <dd class="font-mono text-xs text-muted">{{ alert.record.party.code }}</dd>
            </div>
            <div>
              <dt class="text-muted">Amount</dt>
              <dd class="text-lg font-semibold tabular-nums">{{ money(alert.record.amount) }}</dd>
            </div>
            <div>
              <dt class="text-muted">Date</dt>
              <dd>{{ day(alert.record.date) }}</dd>
            </div>
            <div>
              <dt class="text-muted">
                {{ alert.record.entity_type === 'invoice' ? 'Invoice number' : 'Reference' }}
              </dt>
              <dd>{{ alert.record.number ?? '—' }}</dd>
            </div>
            <div>
              <dt class="text-muted">
                {{ alert.record.entity_type === 'invoice' ? 'Payment status' : 'Method' }}
              </dt>
              <dd class="capitalize">{{ alert.record.detail }}</dd>
            </div>
          </dl>
          <p v-else class="mt-2 text-muted">The flagged record no longer exists.</p>
          <p class="mt-4 text-xs text-muted">
            Flagged by detection run #{{ alert.last_run_id }}. The score sets the order of review;
            it is not the chance that something is fraud.
          </p>
        </div>

      <!-- why it was flagged -->
      <div class="card p-5">
        <h2 class="card-title">Why it was flagged</h2>
        <ul class="mt-1 divide-y divide-line">
          <li v-for="signal in reasons" :key="signal.code" class="py-3">
            <div class="flex flex-wrap items-baseline justify-between gap-2">
              <span class="font-medium">{{ SIGNAL_NAMES[signal.code] ?? signal.code }}</span>
              <span class="text-xs text-muted">
                <span class="font-mono">{{ signal.code }}</span> ·
                {{ signal.source === 'ml' ? 'model' : 'rule' }} · {{ signal.points }} points
              </span>
            </div>
            <p class="mt-1 text-ink2">{{ signal.message }}</p>
            <dl
              v-if="evidenceLines(signal.evidence).length"
              class="mt-2 grid gap-x-4 gap-y-1 rounded-lg bg-subtle px-3 py-2 text-xs text-muted sm:grid-cols-[max-content_1fr]"
            >
              <template v-for="[key, value] in evidenceLines(signal.evidence)" :key="key">
                <dt class="first-letter:uppercase">{{ key }}</dt>
                <dd class="break-words whitespace-pre-line text-ink2 tabular-nums">{{ value }}</dd>
              </template>
            </dl>
          </li>
        </ul>
        <div v-if="ranking" class="mt-1 rounded-lg bg-subtle px-3 py-2">
          <p>
            The score of {{ alert.risk_score }} was set by the model learned from this company's
            closed cases (version {{ ranking.version }}). What mattered most:
          </p>
          <ul class="mt-1">
            <li
              v-for="item in ranking.influences"
              :key="item.text"
              class="flex items-center justify-between gap-3 py-0.5"
            >
              <span class="first-letter:uppercase">{{ item.text }}</span>
              <span
                class="badge shrink-0"
                :class="item.effect === 'raises' ? 'badge-amber' : 'badge-blue'"
              >
                {{ item.effect === 'raises' ? 'Raised it' : 'Lowered it' }}
              </span>
            </li>
          </ul>
        </div>
      </div>

      <!-- explanation -->
      <div class="card p-5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h2 class="card-title">Explanation</h2>
          <div class="flex flex-wrap items-center gap-3">
            <button
              :disabled="explaining"
              class="btn btn-secondary"
              @click="explain(explanation !== null)"
            >
              <AppIcon name="spark" :size="16" />
              {{ explaining ? 'Writing…' : explanation ? 'Write again' : 'Explain' }}
            </button>
          </div>
        </div>
        <ErrorNote v-if="explainError" :text="explainError" />
        <p v-if="explaining" class="mt-3 text-muted">
          Asking the AI; this can take up to a minute.
        </p>
        <AiText v-else-if="explanation" :result="explanation" class="mt-3" />
        <p v-else class="mt-2 text-muted">
          Why the record was flagged and what to check, in plain words.
        </p>
      </div>

      <div v-if="alert.related.length" class="card p-5">
        <h2 class="card-title">Related records</h2>
        <div class="table-wrap mt-3"><table class="table table-flush">
          <thead>
            <tr>
              <th>Record</th>
              <th>Party</th>
              <th>Date</th>
              <th>Number</th>
              <th class="num">Amount</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="record in alert.related" :key="record.ref_code">
              <td>
                <RouterLink
                  :to="`/${record.entity_type === 'invoice' ? 'invoices' : 'payments'}/${record.id}`"
                  class="link ref"
                >
                  {{ record.ref_code }}
                </RouterLink>
              </td>
              <td>{{ record.party.name }}</td>
              <td>{{ day(record.date) }}</td>
              <td>{{ record.number ?? '—' }}</td>
              <td class="num">{{ money(record.amount) }}</td>
            </tr>
          </tbody>
        </table></div>
      </div>

      <div class="grid gap-4 lg:grid-cols-2">
        <!-- notes -->
        <div class="card p-5">
          <h2 class="card-title">Notes</h2>
          <p v-if="alert.notes.length === 0" class="mt-2 text-muted">No notes yet.</p>
          <ul v-else class="mt-3 space-y-3">
            <li v-for="note in alert.notes" :key="note.id">
              <p class="whitespace-pre-wrap">{{ note.note }}</p>
              <p class="text-xs text-muted">{{ note.author }} · {{ when(note.created_at) }}</p>
            </li>
          </ul>
          <form v-if="alert.can_edit" class="mt-4 space-y-2" @submit.prevent="saveNote">
            <label class="field">
              <span class="field-label">Add a note</span>
              <textarea
                v-model="noteText"
                rows="3"
                maxlength="2000"
                class="input"
              />
            </label>
            <button
              :disabled="busy || !noteText.trim()"
              class="btn btn-secondary"
            >
              Save note
            </button>
          </form>
        </div>

        <!-- attachments -->
        <div class="card p-5">
          <h2 class="card-title">Attachments</h2>
          <p v-if="alert.attachments.length === 0" class="mt-2 text-muted">No files yet.</p>
          <ul v-else class="mt-3 space-y-2">
            <li
              v-for="file in alert.attachments"
              :key="file.id"
              class="flex flex-wrap items-baseline justify-between gap-2"
            >
              <button class="link" :disabled="busy" @click="download(file.id)">
                {{ file.file_name }}
              </button>
              <span class="text-xs text-muted">
                {{ size(file.size_bytes) }} · {{ file.uploaded_by }} · {{ when(file.created_at) }}
              </span>
            </li>
          </ul>
          <label
            v-if="alert.can_edit"
            class="mt-4 flex cursor-pointer flex-col items-center gap-1 rounded-xl border border-dashed border-line-strong px-4 py-6 text-center transition-colors focus-within:border-brand hover:bg-subtle"
          >
            <AppIcon name="upload" :size="22" class="text-link" />
            <span class="font-medium">Attach a file</span>
            <span class="text-xs text-muted">PDF, PNG, JPEG or CSV, up to 5 MB</span>
            <input
              type="file"
              accept=".pdf,.png,.jpg,.jpeg,.csv"
              aria-label="Attach a file"
              :disabled="busy"
              class="sr-only"
              @change="upload"
            />
          </label>
        </div>
      </div>
        </div>

        <div class="min-w-0 space-y-4">
        <!-- who and what next -->
        <div class="card space-y-3 p-5">
          <h2 class="card-title">Review</h2>
          <dl class="space-y-1">
            <div class="flex justify-between gap-2">
              <dt class="text-muted">Assigned to</dt>
              <dd>{{ alert.assignee?.email ?? 'Nobody' }}</dd>
            </div>
            <div v-if="alert.assigned_at" class="flex justify-between gap-2">
              <dt class="text-muted">Since</dt>
              <dd>{{ when(alert.assigned_at) }}</dd>
            </div>
            <div v-if="alert.closed_at" class="flex justify-between gap-2">
              <dt class="text-muted">Closed</dt>
              <dd>{{ when(alert.closed_at) }}</dd>
            </div>
          </dl>

          <template v-if="alert.can_edit">
            <div v-if="!closed" class="space-y-2 border-t border-line pt-3">
              <label class="field">
                <span class="field-label">Assign</span>
                <select v-model="assignTo" class="input">
                  <option value="">Nobody</option>
                  <option v-for="person in assignees" :key="person.id" :value="String(person.id)">
                    {{ person.email }}
                  </option>
                </select>
              </label>
              <div class="flex flex-wrap gap-2">
                <button
                  :disabled="busy || assignTo === (alert.assignee ? String(alert.assignee.id) : '')"
                  class="btn btn-secondary"
                  @click="assign"
                >
                  Save assignee
                </button>
                <button
                  v-if="alert.assignee?.id !== auth.user?.id"
                  :disabled="busy"
                  class="btn btn-secondary"
                  @click="assignToMe"
                >
                  Assign to me
                </button>
              </div>
              <div class="flex flex-wrap gap-2 pt-1">
                <button
                  v-if="alert.status === 'open'"
                  :disabled="busy"
                  class="btn btn-primary"
                  @click="startReview"
                >
                  Start review
                </button>
                <button
                  v-else
                  :disabled="busy"
                  class="btn btn-secondary"
                  @click="backToQueue"
                >
                  Return to open
                </button>
              </div>
            </div>
            <div v-else class="border-t border-line pt-3">
              <button
                :disabled="busy"
                class="btn btn-secondary"
                @click="reopen"
              >
                Reopen for review
              </button>
            </div>
          </template>
          <p v-else class="border-t border-line pt-3 text-muted">
            You can read this case but not change it.
          </p>
        </div>

      <!-- close the case -->
      <div
        v-if="alert.can_edit && !closed"
        class="card divide-y divide-line p-5"
      >
        <form class="space-y-3 pb-5" @submit.prevent="resolve">
          <h2 class="card-title">Something was wrong</h2>
          <label class="field">
            <span class="field-label">What was it?</span>
            <select
              v-model="outcome"
              required
              class="input"
            >
              <option value="" disabled>Choose an outcome</option>
              <option v-for="(name, key) in OUTCOME_NAMES" :key="key" :value="key">
                {{ name }}
              </option>
            </select>
          </label>
          <label class="field">
            <span class="field-label">Note <span class="optional">(optional)</span></span>
            <textarea
              v-model="resolveNote"
              rows="2"
              maxlength="2000"
              class="input"
            />
          </label>
          <button :disabled="busy || !outcome" class="btn btn-primary">
            Resolve case
          </button>
        </form>
        <form class="space-y-3 pt-5" @submit.prevent="markFalseAlarm">
          <h2 class="card-title">Nothing was wrong</h2>
          <label class="field">
            <span class="field-label">Why is this fine?</span>
            <textarea
              v-model="falseAlarmReason"
              rows="3"
              required
              maxlength="2000"
              class="input"
            />
          </label>
          <button
            :disabled="busy || !falseAlarmReason.trim()"
            class="btn btn-secondary"
          >
            Mark as false alarm
          </button>
        </form>
      </div>

      <!-- history -->
      <div class="card p-5">
        <h2 class="card-title">History</h2>
        <p v-if="alert.history.length === 0" class="mt-2 text-muted">
          Nothing has happened to this case yet.
        </p>
        <ol v-else class="mt-4 space-y-4 border-l border-line pl-5">
          <li v-for="event in alert.history" :key="event.id" class="relative">
            <span class="absolute top-1.5 -left-[1.5625rem] size-2.5 rounded-full border-2 border-surface bg-brand" />
            <p>{{ event.summary }}</p>
            <p class="text-xs text-muted">
              {{ event.user ?? 'System' }} · {{ when(event.at) }}
            </p>
          </li>
        </ol>
      </div>
        </div>
      </div>
    </template>
    <PageSkeleton v-else-if="!error" />
  </section>
</template>
