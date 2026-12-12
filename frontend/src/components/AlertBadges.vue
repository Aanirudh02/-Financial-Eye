<script setup lang="ts">
import { STATUS_NAMES, type AlertLevel, type AlertStatus } from '../api/alerts'

defineProps<{ level?: AlertLevel; score?: number; status?: AlertStatus }>()

const levelStyles: Record<AlertLevel, string> = {
  high: 'bg-red-100 text-red-800',
  medium: 'bg-amber-100 text-amber-900',
  low: 'bg-slate-100 text-slate-700',
}
const statusStyles: Record<AlertStatus, string> = {
  open: 'bg-sky-100 text-sky-900',
  in_review: 'bg-violet-100 text-violet-900',
  resolved: 'bg-teal-100 text-teal-900',
  false_alarm: 'bg-slate-100 text-slate-600',
}
</script>

<template>
  <span class="inline-flex gap-1">
    <span
      v-if="level"
      class="rounded px-2 py-0.5 text-xs font-medium capitalize tabular-nums"
      :class="levelStyles[level]"
    >
      {{ level }}<template v-if="score !== undefined"> · {{ score }}</template>
    </span>
    <span
      v-if="status"
      class="rounded px-2 py-0.5 text-xs font-medium"
      :class="statusStyles[status]"
    >
      {{ STATUS_NAMES[status] }}
    </span>
  </span>
</template>
