<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ApiError } from '../api/client'
import {
  getApprovalLimits,
  LIMIT_LABELS,
  putApprovalLimits,
  type ApprovalLimits,
} from '../api/settings'
import { money } from '../format'
import { toast } from '../ui/feedback'
import ErrorNote from './ErrorNote.vue'

defineProps<{ canEdit: boolean }>()

const kinds = Object.keys(LIMIT_LABELS) as (keyof ApprovalLimits)[]
const saved = ref<ApprovalLimits | null>(null)
const form = reactive<Record<keyof ApprovalLimits, string>>({
  sales: '',
  purchase: '',
  in: '',
  out: '',
})
const editing = ref(false)
const busy = ref(false)
const error = ref<string | null>(null)

function fill(limits: ApprovalLimits) {
  saved.value = limits
  for (const kind of kinds) form[kind] = limits[kind] ? String(Number(limits[kind])) : ''
}

async function load() {
  try {
    fill(await getApprovalLimits())
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not load the approval limits'
  }
}

async function save() {
  busy.value = true
  error.value = null
  const body = Object.fromEntries(kinds.map((k) => [k, form[k].trim() || null])) as unknown as ApprovalLimits
  try {
    fill(await putApprovalLimits(body))
    editing.value = false
    toast('Approval limits are saved. They apply from the next detection run.')
  } catch (e) {
    error.value =
      e instanceof ApiError && e.status === 422
        ? 'Each limit must be an amount above zero, or left empty.'
        : e instanceof ApiError
          ? e.message
          : 'Could not save'
  } finally {
    busy.value = false
  }
}

function cancel() {
  if (saved.value) fill(saved.value)
  editing.value = false
  error.value = null
}

onMounted(load)
</script>

<template>
  <div class="card p-5">
    <div class="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 class="card-title">Approval limits</h2>
        <p class="text-muted">
          The amount above which a document needs someone's approval. Detection flags records that
          sit just below a limit, especially when one party or one user keeps doing it, because
          that is how a large purchase gets split. With no limit set, this check is off.
        </p>
      </div>
      <button v-if="canEdit && !editing && saved" class="btn btn-secondary" @click="editing = true">
        Edit limits
      </button>
    </div>
    <ErrorNote v-if="error" :text="error" class="mt-3" />

    <form v-if="editing" class="mt-4" @submit.prevent="save">
      <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <label v-for="kind in kinds" :key="kind" class="field">
          <span class="field-label">{{ LIMIT_LABELS[kind] }}</span>
          <input
            v-model="form[kind]"
            inputmode="decimal"
            placeholder="No limit"
            class="input tabular-nums"
          />
        </label>
      </div>
      <div class="mt-4 flex justify-end gap-2">
        <button type="button" class="btn btn-secondary" :disabled="busy" @click="cancel">
          Cancel
        </button>
        <button type="submit" class="btn btn-primary" :disabled="busy">
          {{ busy ? 'Saving…' : 'Save limits' }}
        </button>
      </div>
    </form>
    <dl v-else-if="saved" class="facts mt-4 grid grid-cols-2 gap-5 lg:grid-cols-4">
      <div v-for="kind in kinds" :key="kind">
        <dt class="text-muted">{{ LIMIT_LABELS[kind] }}</dt>
        <dd class="text-lg font-semibold tabular-nums">
          {{ saved[kind] ? money(saved[kind]) : 'No limit' }}
        </dd>
      </div>
    </dl>
    <p v-if="!canEdit && saved" class="mt-3 text-xs text-muted">
      Only a company administrator can change the limits.
    </p>
  </div>
</template>
