<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ total: number }>()
const page = defineModel<number>('page', { required: true })
const pageSize = defineModel<number>('pageSize', { required: true })

const sizes = [10, 25, 50, 100]
const pageCount = computed(() => Math.max(1, Math.ceil(props.total / pageSize.value)))
const first = computed(() => (props.total === 0 ? 0 : (page.value - 1) * pageSize.value + 1))
const last = computed(() => Math.min(props.total, page.value * pageSize.value))

function changeSize(event: Event) {
  pageSize.value = Number((event.target as HTMLSelectElement).value)
  page.value = 1
}
</script>

<template>
  <div class="flex flex-wrap items-center justify-end gap-x-6 gap-y-2 text-sm text-slate-600">
    <label class="flex items-center gap-2">
      Rows per page
      <select
        :value="pageSize"
        class="rounded border border-slate-300 bg-white px-2 py-1"
        @change="changeSize"
      >
        <option v-for="size in sizes" :key="size" :value="size">{{ size }}</option>
      </select>
    </label>
    <span class="tabular-nums" aria-live="polite">{{ first }}–{{ last }} of {{ total }}</span>
    <div class="flex gap-1">
      <button
        :disabled="page <= 1"
        aria-label="Previous page"
        class="rounded border border-slate-300 px-3 py-1 hover:bg-slate-50 disabled:opacity-40"
        @click="page--"
      >
        ‹
      </button>
      <button
        :disabled="page >= pageCount"
        aria-label="Next page"
        class="rounded border border-slate-300 px-3 py-1 hover:bg-slate-50 disabled:opacity-40"
        @click="page++"
      >
        ›
      </button>
    </div>
  </div>
</template>
