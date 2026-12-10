<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ total: number; pageSize: number; noun: [string, string] }>()
const page = defineModel<number>({ required: true })

const pageCount = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))
</script>

<template>
  <div v-if="total > 0" class="flex items-center justify-between text-sm">
    <span class="text-slate-600">{{ total }} {{ total === 1 ? noun[0] : noun[1] }}</span>
    <div class="flex items-center gap-2">
      <button
        :disabled="page <= 1"
        class="rounded border border-slate-300 px-3 py-1 disabled:opacity-40"
        @click="page--"
      >
        Previous
      </button>
      <span>Page {{ page }} of {{ pageCount }}</span>
      <button
        :disabled="page >= pageCount"
        class="rounded border border-slate-300 px-3 py-1 disabled:opacity-40"
        @click="page++"
      >
        Next
      </button>
    </div>
  </div>
</template>
