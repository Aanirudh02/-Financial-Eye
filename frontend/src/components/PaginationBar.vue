<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ total: number }>()
const page = defineModel<number>('page', { required: true })
const pageSize = defineModel<number>('pageSize', { required: true })

const sizes = [10, 25, 50, 100]
const pageCount = computed(() => Math.max(1, Math.ceil(props.total / pageSize.value)))
const first = computed(() =>
  props.total === 0 ? 0 : Math.min(props.total, (page.value - 1) * pageSize.value + 1),
)
const last = computed(() => Math.min(props.total, page.value * pageSize.value))
const number = (value: number) => value.toLocaleString('en-IN')

/** The list goes back to page 1 itself when the size changes. */
function changeSize(event: Event) {
  pageSize.value = Number((event.target as HTMLSelectElement).value)
}
</script>

<template>
  <div
    class="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-t border-line px-5 py-2.5 text-muted sm:justify-end sm:gap-x-6"
  >
    <label class="flex items-center gap-2">
      <span class="max-sm:sr-only">Rows per page</span>
      <select :value="pageSize" class="input input-auto h-8" @change="changeSize">
        <option v-for="size in sizes" :key="size" :value="size">{{ size }}</option>
      </select>
    </label>
    <span class="tabular-nums" aria-live="polite">
      {{ number(first) }}–{{ number(last) }} of {{ number(total) }}
    </span>
    <div class="flex gap-1">
      <button
        type="button"
        :disabled="page <= 1"
        aria-label="Previous page"
        title="Previous page"
        class="btn-icon border border-line"
        @click="page--"
      >
        <AppIcon name="left" :size="16" />
      </button>
      <button
        type="button"
        :disabled="page >= pageCount"
        aria-label="Next page"
        title="Next page"
        class="btn-icon border border-line"
        @click="page++"
      >
        <AppIcon name="right" :size="16" />
      </button>
    </div>
  </div>
</template>
