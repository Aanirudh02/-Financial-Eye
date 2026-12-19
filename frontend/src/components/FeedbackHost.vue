<script setup lang="ts">
import { ref, watch } from 'vue'
import { ApiError } from '../api/client'
import { confirmRequest, dismissToast, toasts } from '../ui/feedback'
import AppDialog from './AppDialog.vue'
import AppIcon from './AppIcon.vue'
import ErrorNote from './ErrorNote.vue'

/** One place, in App.vue, for the "are you sure?" dialog and the short messages. */
const busy = ref(false)
const error = ref<string | null>(null)
watch(confirmRequest, () => (error.value = null))

async function confirm() {
  const request = confirmRequest.value
  if (!request) return
  busy.value = true
  error.value = null
  try {
    await request.run()
    confirmRequest.value = null
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : request.fallback
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <AppDialog
    v-if="confirmRequest"
    :title="confirmRequest.title"
    size="sm"
    :busy="busy"
    @close="confirmRequest = null"
  >
    <p class="text-ink2">{{ confirmRequest.text }}</p>
    <ErrorNote v-if="error" :text="error" class="mt-4" />
    <div class="mt-6 flex justify-end gap-2">
      <button type="button" autofocus class="btn btn-secondary" :disabled="busy" @click="confirmRequest = null">
        {{ confirmRequest.keep ?? 'Cancel' }}
      </button>
      <button type="button" class="btn btn-danger" :disabled="busy" @click="confirm">
        {{ busy ? 'Working…' : confirmRequest.action }}
      </button>
    </div>
  </AppDialog>

  <div
    role="status"
    class="app-chrome pointer-events-none fixed inset-x-4 bottom-4 z-50 flex flex-col items-end gap-2"
  >
    <div
      v-for="item in toasts"
      :key="item.id"
      class="popover pointer-events-auto flex max-w-sm items-center gap-3 py-2 pr-2 pl-4"
    >
      <AppIcon name="check" class="text-link" />
      <span>{{ item.text }}</span>
      <button class="btn-icon" aria-label="Dismiss" @click="dismissToast(item.id)">
        <AppIcon name="close" :size="16" />
      </button>
    </div>
  </div>
</template>
