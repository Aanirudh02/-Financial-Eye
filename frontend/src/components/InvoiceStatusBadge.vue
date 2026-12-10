<script setup lang="ts">
import type { InvoiceStatus } from '../api/finance'

defineProps<{ status: InvoiceStatus; overdue?: boolean }>()

const styles: Record<InvoiceStatus, { label: string; css: string }> = {
  unpaid: { label: 'Unpaid', css: 'bg-slate-100 text-slate-800' },
  partial: { label: 'Part paid', css: 'bg-sky-100 text-sky-900' },
  paid: { label: 'Paid', css: 'bg-green-100 text-green-800' },
  cancelled: { label: 'Cancelled', css: 'bg-slate-100 text-slate-500 line-through' },
}
</script>

<template>
  <span class="inline-flex gap-1">
    <span class="rounded px-2 py-0.5 text-xs font-medium" :class="styles[status].css">
      {{ styles[status].label }}
    </span>
    <span v-if="overdue" class="rounded bg-red-100 px-2 py-0.5 text-xs font-medium text-red-800">
      Overdue
    </span>
  </span>
</template>
