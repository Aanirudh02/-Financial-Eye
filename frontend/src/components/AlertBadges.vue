<script setup lang="ts">
import { STATUS_NAMES, type AlertLevel, type AlertStatus } from '../api/alerts'

defineProps<{ level?: AlertLevel; score?: number; status?: AlertStatus }>()

const levelStyles: Record<AlertLevel, string> = {
  high: 'badge-red',
  medium: 'badge-amber',
  low: 'badge-neutral',
}
const statusStyles: Record<AlertStatus, string> = {
  open: 'badge-blue',
  in_review: 'badge-violet',
  resolved: 'badge-teal',
  false_alarm: 'badge-neutral',
}
</script>

<template>
  <span class="inline-flex flex-wrap gap-1.5">
    <span v-if="level" class="badge capitalize tabular-nums" :class="levelStyles[level]">
      {{ level }}<template v-if="score !== undefined"> · {{ score }}</template>
    </span>
    <span v-if="status" class="badge badge-dot" :class="statusStyles[status]">
      {{ STATUS_NAMES[status] }}
    </span>
  </span>
</template>
