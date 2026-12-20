<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ApiError } from '../api/client'
import { getOpeningBalance, putOpeningBalance, type OpeningBalance } from '../api/forecast'
import { day, isoToday, money } from '../format'
import { toast } from '../ui/feedback'
import ErrorNote from './ErrorNote.vue'

defineProps<{ canEdit: boolean }>()
const emit = defineEmits<{ saved: [] }>()

const saved = ref<OpeningBalance | null>(null)
const amount = ref('')
const asOf = ref('')
const editing = ref(false)
const busy = ref(false)
const error = ref<string | null>(null)

function fill(value: OpeningBalance) {
  saved.value = value
  amount.value = value.amount ?? ''
  asOf.value = value.as_of ?? ''
}

async function load() {
  try {
    fill(await getOpeningBalance())
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not load the opening balance'
  }
}

async function save(remove = false) {
  busy.value = true
  error.value = null
  try {
    fill(
      await putOpeningBalance(
        remove ? { amount: null, as_of: null } : { amount: amount.value.trim(), as_of: asOf.value },
      ),
    )
    editing.value = false
    toast(remove ? 'Opening balance removed.' : 'Opening balance saved. Update the forecast to use it.')
    emit('saved')
  } catch (e) {
    error.value =
      e instanceof ApiError && e.status === 422
        ? 'Give the amount in the bank and the day it was counted (not a future day).'
        : e instanceof ApiError
          ? e.message
          : 'Could not save'
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="card p-5">
    <div class="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 class="card-title">Opening cash balance</h2>
        <p class="text-muted">
          The books do not say how much cash the company holds, only what came in and went out. Enter
          what was in the bank at the end of a day, and the forecast adds the money in and out since
          then to show an expected balance. Without it, no balance is forecast.
        </p>
      </div>
      <button v-if="canEdit && !editing && saved" class="btn btn-secondary" @click="editing = true">
        {{ saved.amount === null ? 'Enter a balance' : 'Change' }}
      </button>
    </div>
    <ErrorNote v-if="error" :text="error" class="mt-3" />

    <form v-if="editing" class="mt-4" @submit.prevent="save()">
      <div class="grid gap-4 sm:grid-cols-2">
        <label class="field">
          <span class="field-label">Cash in the bank (₹)</span>
          <input v-model="amount" inputmode="decimal" required class="input tabular-nums" />
        </label>
        <label class="field">
          <span class="field-label">At the end of</span>
          <input v-model="asOf" type="date" required :max="isoToday()" class="input" />
        </label>
      </div>
      <div class="mt-4 flex flex-wrap justify-end gap-2">
        <button
          v-if="saved?.amount !== null"
          type="button"
          class="btn btn-secondary"
          :disabled="busy"
          @click="save(true)"
        >
          Remove
        </button>
        <button type="button" class="btn btn-secondary" :disabled="busy" @click="fill(saved!); editing = false">
          Cancel
        </button>
        <button type="submit" class="btn btn-primary" :disabled="busy">
          {{ busy ? 'Saving…' : 'Save' }}
        </button>
      </div>
    </form>
    <p v-else-if="saved?.amount != null" class="mt-4">
      <span class="font-display text-2xl font-semibold tabular-nums">{{ money(saved.amount) }}</span>
      <span class="ml-2 text-muted">at the end of {{ day(saved.as_of) }}</span>
    </p>
    <p v-else-if="saved" class="mt-4 text-muted">No opening balance entered.</p>
    <p v-if="!canEdit && saved" class="mt-3 text-xs text-muted">
      Only a company administrator can change it.
    </p>
  </div>
</template>
