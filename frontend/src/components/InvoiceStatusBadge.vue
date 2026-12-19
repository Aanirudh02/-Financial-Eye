<script setup lang="ts">
import type { InvoiceStatus } from '../api/finance'

defineProps<{ status: InvoiceStatus; overdue?: boolean }>()

// "Paid" is teal: green belongs to the brand
const styles: Record<InvoiceStatus, { label: string; css: string }> = {
  unpaid: { label: 'Unpaid', css: 'badge-neutral' },
  partial: { label: 'Part paid', css: 'badge-blue' },
  paid: { label: 'Paid', css: 'badge-teal' },
  cancelled: { label: 'Cancelled', css: 'badge-neutral line-through' },
}
</script>

<template>
  <span class="inline-flex gap-1.5">
    <span class="badge badge-dot" :class="styles[status].css">{{ styles[status].label }}</span>
    <span v-if="overdue" class="badge badge-red">Overdue</span>
  </span>
</template>
