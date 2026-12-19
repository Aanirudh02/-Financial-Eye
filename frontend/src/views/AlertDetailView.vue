<script setup lang="ts">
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
import { ApiError } from '../api/client'
import { SIGNAL_NAMES } from '../api/detection'
import AiText from '../components/AiText.vue'
import AlertBadges from '../components/AlertBadges.vue'
import { day, money } from '../format'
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

const when = (value: string) =>
  new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(value),
  )
const size = (bytes: number) =>
  bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1048576).toFixed(1)} MB`

/** Evidence as readable lines; the related references are shown as links below. */
function evidenceLines(evidence: Record<string, unknown>): [string, string][] {
  return Object.entries(evidence)
    .filter(([key]) => key !== 'related')
    .map(([key, value]) => [
      key.replaceAll('_', ' '),
      Array.isArray(value)
        ? value.join(', ')
        : typeof value === 'object' && value !== null
          ? JSON.stringify(value)
          : String(value),
    ])
}
</script>

<template>
  <section class="space-y-4">
    <button class="text-sm text-slate-600 underline" @click="back">← Investigation queue</button>
    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <template v-if="alert">
      <div class="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 class="text-lg font-medium">
            Case {{ alert.id }}
            <span v-if="alert.record" class="font-mono text-slate-600">
              · {{ alert.record.ref_code }}
            </span>
          </h2>
          <p class="mt-1 flex flex-wrap items-center gap-2 text-sm text-slate-600">
            <AlertBadges :level="alert.risk_level" :score="alert.risk_score" :status="alert.status" />
            <span v-if="alert.outcome" class="font-medium text-slate-800">
              {{ OUTCOME_NAMES[alert.outcome] }}
            </span>
            <span v-if="!alert.is_active">
              · a later detection run no longer flags this record
            </span>
          </p>
        </div>
      </div>

      <div class="grid gap-4 lg:grid-cols-[2fr_1fr]">
        <!-- the record -->
        <div class="rounded-lg border border-slate-200 bg-white p-6">
          <h3 class="font-medium">Flagged record</h3>
          <dl v-if="alert.record" class="mt-3 grid gap-3 text-sm sm:grid-cols-3">
            <div>
              <dt class="text-slate-500">Record</dt>
              <dd>
                <RouterLink :to="recordLink!" class="font-mono underline">
                  {{ alert.record.ref_code }}
                </RouterLink>
              </dd>
              <dd class="text-slate-500 capitalize">{{ alert.record.kind }}</dd>
            </div>
            <div>
              <dt class="text-slate-500">
                {{ alert.record.party.party_type === 'customer' ? 'Customer' : 'Supplier' }}
              </dt>
              <dd>
                <RouterLink :to="`/parties/${alert.record.party.id}`" class="underline">
                  {{ alert.record.party.name }}
                </RouterLink>
              </dd>
              <dd class="font-mono text-xs text-slate-500">{{ alert.record.party.code }}</dd>
            </div>
            <div>
              <dt class="text-slate-500">Amount</dt>
              <dd class="font-medium tabular-nums">{{ money(alert.record.amount) }}</dd>
            </div>
            <div>
              <dt class="text-slate-500">Date</dt>
              <dd>{{ day(alert.record.date) }}</dd>
            </div>
            <div>
              <dt class="text-slate-500">
                {{ alert.record.entity_type === 'invoice' ? 'Invoice number' : 'Reference' }}
              </dt>
              <dd>{{ alert.record.number ?? '—' }}</dd>
            </div>
            <div>
              <dt class="text-slate-500">
                {{ alert.record.entity_type === 'invoice' ? 'Payment status' : 'Method' }}
              </dt>
              <dd class="capitalize">{{ alert.record.detail }}</dd>
            </div>
          </dl>
          <p v-else class="mt-2 text-sm text-slate-500">The flagged record no longer exists.</p>
          <p class="mt-4 text-xs text-slate-500">
            Flagged by detection run #{{ alert.last_run_id }}. The score sets the order of review;
            it is not the chance that something is fraud.
          </p>
        </div>

        <!-- who and what next -->
        <div class="space-y-3 rounded-lg border border-slate-200 bg-white p-6 text-sm">
          <h3 class="font-medium">Review</h3>
          <dl class="space-y-1">
            <div class="flex justify-between gap-2">
              <dt class="text-slate-500">Assigned to</dt>
              <dd>{{ alert.assignee?.email ?? 'Nobody' }}</dd>
            </div>
            <div v-if="alert.assigned_at" class="flex justify-between gap-2">
              <dt class="text-slate-500">Since</dt>
              <dd>{{ when(alert.assigned_at) }}</dd>
            </div>
            <div v-if="alert.closed_at" class="flex justify-between gap-2">
              <dt class="text-slate-500">Closed</dt>
              <dd>{{ when(alert.closed_at) }}</dd>
            </div>
          </dl>

          <template v-if="alert.can_edit">
            <div v-if="!closed" class="space-y-2 border-t border-slate-100 pt-3">
              <label class="flex flex-col gap-1">
                <span class="text-slate-600">Assign</span>
                <select
                  v-model="assignTo"
                  class="rounded border border-slate-300 bg-white px-2 py-1.5"
                >
                  <option value="">Nobody</option>
                  <option v-for="person in assignees" :key="person.id" :value="String(person.id)">
                    {{ person.email }}
                  </option>
                </select>
              </label>
              <div class="flex flex-wrap gap-2">
                <button
                  :disabled="busy || assignTo === (alert.assignee ? String(alert.assignee.id) : '')"
                  class="rounded border border-slate-300 px-3 py-1.5 hover:bg-slate-50 disabled:opacity-40"
                  @click="assign"
                >
                  Save assignee
                </button>
                <button
                  v-if="alert.assignee?.id !== auth.user?.id"
                  :disabled="busy"
                  class="rounded border border-slate-300 px-3 py-1.5 hover:bg-slate-50 disabled:opacity-40"
                  @click="assignToMe"
                >
                  Assign to me
                </button>
              </div>
              <div class="flex flex-wrap gap-2 pt-1">
                <button
                  v-if="alert.status === 'open'"
                  :disabled="busy"
                  class="rounded bg-slate-900 px-3 py-1.5 font-medium text-white hover:bg-slate-700 disabled:opacity-50"
                  @click="startReview"
                >
                  Start review
                </button>
                <button
                  v-else
                  :disabled="busy"
                  class="rounded border border-slate-300 px-3 py-1.5 hover:bg-slate-50 disabled:opacity-40"
                  @click="backToQueue"
                >
                  Return to open
                </button>
              </div>
            </div>
            <div v-else class="border-t border-slate-100 pt-3">
              <button
                :disabled="busy"
                class="rounded border border-slate-300 px-3 py-1.5 hover:bg-slate-50 disabled:opacity-40"
                @click="reopen"
              >
                Reopen for review
              </button>
            </div>
          </template>
          <p v-else class="border-t border-slate-100 pt-3 text-slate-500">
            You can read this case but not change it.
          </p>
        </div>
      </div>

      <!-- close the case -->
      <div
        v-if="alert.can_edit && !closed"
        class="grid gap-4 rounded-lg border border-slate-200 bg-white p-6 text-sm md:grid-cols-2"
      >
        <form class="space-y-2" @submit.prevent="resolve">
          <h3 class="font-medium">Resolve: something was wrong</h3>
          <label class="flex flex-col gap-1">
            <span class="text-slate-600">What was it?</span>
            <select
              v-model="outcome"
              required
              class="rounded border border-slate-300 bg-white px-2 py-1.5"
            >
              <option value="" disabled>Choose an outcome</option>
              <option v-for="(name, key) in OUTCOME_NAMES" :key="key" :value="key">
                {{ name }}
              </option>
            </select>
          </label>
          <label class="flex flex-col gap-1">
            <span class="text-slate-600">Note (optional)</span>
            <textarea
              v-model="resolveNote"
              rows="2"
              maxlength="2000"
              class="rounded border border-slate-300 px-2 py-1.5"
            />
          </label>
          <button
            :disabled="busy || !outcome"
            class="rounded bg-slate-900 px-3 py-1.5 font-medium text-white hover:bg-slate-700 disabled:opacity-50"
          >
            Resolve case
          </button>
        </form>
        <form class="space-y-2" @submit.prevent="markFalseAlarm">
          <h3 class="font-medium">False alarm: nothing wrong</h3>
          <label class="flex flex-col gap-1">
            <span class="text-slate-600">Why is this fine? (required)</span>
            <textarea
              v-model="falseAlarmReason"
              rows="3"
              required
              maxlength="2000"
              class="rounded border border-slate-300 px-2 py-1.5"
            />
          </label>
          <button
            :disabled="busy || !falseAlarmReason.trim()"
            class="rounded border border-slate-300 px-3 py-1.5 font-medium hover:bg-slate-50 disabled:opacity-40"
          >
            Mark as false alarm
          </button>
        </form>
      </div>

      <!-- explanation -->
      <div class="rounded-lg border border-slate-200 bg-white p-6">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="font-medium">Explanation</h3>
          <div class="flex flex-wrap items-center gap-3 text-sm">
            <button
              :disabled="explaining"
              class="rounded border border-slate-300 px-3 py-1.5 hover:bg-slate-50 disabled:opacity-40"
              @click="explain(explanation !== null)"
            >
              {{ explaining ? 'Writing…' : explanation ? 'Write again' : 'Explain' }}
            </button>
            <RouterLink :to="`/investigation/${alert.id}/report`" class="underline">
              Investigation report
            </RouterLink>
          </div>
        </div>
        <p v-if="explainError" role="alert" class="mt-2 text-sm text-red-700">{{ explainError }}</p>
        <p v-if="explaining" class="mt-3 text-sm text-slate-500">
          Asking the AI; this can take up to a minute.
        </p>
        <AiText v-else-if="explanation" :result="explanation" class="mt-3" />
        <p v-else class="mt-2 text-sm text-slate-500">
          Why the record was flagged and what to check, in plain words.
        </p>
      </div>

      <!-- why it was flagged -->
      <div class="rounded-lg border border-slate-200 bg-white p-6">
        <h3 class="font-medium">Why it was flagged</h3>
        <ul class="mt-3 divide-y divide-slate-100 text-sm">
          <li v-for="signal in alert.signals" :key="signal.code" class="py-3">
            <div class="flex flex-wrap items-baseline justify-between gap-2">
              <span class="font-medium">{{ SIGNAL_NAMES[signal.code] ?? signal.code }}</span>
              <span class="text-xs text-slate-500">
                <span class="font-mono">{{ signal.code }}</span> ·
                {{ signal.source === 'ml' ? 'model' : 'rule' }} · {{ signal.points }} points
              </span>
            </div>
            <p class="mt-1 text-slate-700">{{ signal.message }}</p>
            <dl
              v-if="evidenceLines(signal.evidence).length"
              class="mt-2 grid gap-x-4 gap-y-0.5 text-xs text-slate-600 sm:grid-cols-[max-content_1fr]"
            >
              <template v-for="[key, value] in evidenceLines(signal.evidence)" :key="key">
                <dt class="capitalize text-slate-500">{{ key }}</dt>
                <dd class="tabular-nums">{{ value }}</dd>
              </template>
            </dl>
          </li>
        </ul>
      </div>

      <div v-if="alert.related.length" class="rounded-lg border border-slate-200 bg-white p-6">
        <h3 class="font-medium">Related records</h3>
        <table class="mt-3 w-full text-left text-sm">
          <thead class="text-slate-600">
            <tr>
              <th class="py-1 font-medium">Record</th>
              <th class="py-1 font-medium">Party</th>
              <th class="py-1 font-medium">Date</th>
              <th class="py-1 font-medium">Number</th>
              <th class="py-1 text-right font-medium">Amount</th>
            </tr>
          </thead>
          <tbody class="tabular-nums">
            <tr v-for="record in alert.related" :key="record.ref_code">
              <td class="py-1 font-mono">
                <RouterLink
                  :to="`/${record.entity_type === 'invoice' ? 'invoices' : 'payments'}/${record.id}`"
                  class="underline"
                >
                  {{ record.ref_code }}
                </RouterLink>
              </td>
              <td class="py-1">{{ record.party.name }}</td>
              <td class="py-1">{{ day(record.date) }}</td>
              <td class="py-1">{{ record.number ?? '—' }}</td>
              <td class="py-1 text-right">{{ money(record.amount) }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="grid gap-4 lg:grid-cols-2">
        <!-- notes -->
        <div class="rounded-lg border border-slate-200 bg-white p-6 text-sm">
          <h3 class="font-medium">Notes</h3>
          <p v-if="alert.notes.length === 0" class="mt-2 text-slate-500">No notes yet.</p>
          <ul v-else class="mt-3 space-y-3">
            <li v-for="note in alert.notes" :key="note.id">
              <p class="whitespace-pre-wrap">{{ note.note }}</p>
              <p class="text-xs text-slate-500">{{ note.author }} · {{ when(note.created_at) }}</p>
            </li>
          </ul>
          <form v-if="alert.can_edit" class="mt-4 space-y-2" @submit.prevent="saveNote">
            <label class="flex flex-col gap-1">
              <span class="text-slate-600">Add a note</span>
              <textarea
                v-model="noteText"
                rows="3"
                maxlength="2000"
                class="rounded border border-slate-300 px-2 py-1.5"
              />
            </label>
            <button
              :disabled="busy || !noteText.trim()"
              class="rounded border border-slate-300 px-3 py-1.5 hover:bg-slate-50 disabled:opacity-40"
            >
              Save note
            </button>
          </form>
        </div>

        <!-- attachments -->
        <div class="rounded-lg border border-slate-200 bg-white p-6 text-sm">
          <h3 class="font-medium">Attachments</h3>
          <p v-if="alert.attachments.length === 0" class="mt-2 text-slate-500">None.</p>
          <ul v-else class="mt-3 space-y-2">
            <li
              v-for="file in alert.attachments"
              :key="file.id"
              class="flex flex-wrap items-baseline justify-between gap-2"
            >
              <button class="underline" :disabled="busy" @click="download(file.id)">
                {{ file.file_name }}
              </button>
              <span class="text-xs text-slate-500">
                {{ size(file.size_bytes) }} · {{ file.uploaded_by }} · {{ when(file.created_at) }}
              </span>
            </li>
          </ul>
          <label v-if="alert.can_edit" class="mt-4 flex flex-col gap-1">
            <span class="text-slate-600">Attach a file</span>
            <input
              type="file"
              accept=".pdf,.png,.jpg,.jpeg,.csv"
              :disabled="busy"
              class="text-sm"
              @change="upload"
            />
            <span class="text-xs text-slate-500">PDF, PNG, JPEG or CSV, up to 5 MB.</span>
          </label>
        </div>
      </div>

      <!-- history -->
      <div class="rounded-lg border border-slate-200 bg-white p-6 text-sm">
        <h3 class="font-medium">History</h3>
        <p v-if="alert.history.length === 0" class="mt-2 text-slate-500">
          Nothing has happened to this case yet.
        </p>
        <ol v-else class="mt-3 space-y-2 border-l border-slate-200 pl-4">
          <li v-for="event in alert.history" :key="event.id">
            <p>{{ event.summary }}</p>
            <p class="text-xs text-slate-500">
              {{ event.user ?? 'System' }} · {{ when(event.at) }}
            </p>
          </li>
        </ol>
      </div>
    </template>
  </section>
</template>
