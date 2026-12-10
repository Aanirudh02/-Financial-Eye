<script setup lang="ts">
import type { ImportStatus } from '../api/imports'

defineProps<{ status: ImportStatus }>()

const styles: Record<ImportStatus, { label: string; css: string }> = {
  completed: { label: 'Imported', css: 'bg-green-100 text-green-800' },
  completed_with_errors: { label: 'Partly imported', css: 'bg-amber-100 text-amber-900' },
  failed: { label: 'Not imported', css: 'bg-red-100 text-red-800' },
}
</script>

<template>
  <span class="rounded px-2 py-0.5 text-xs font-medium" :class="styles[status].css">
    {{ styles[status].label }}
  </span>
</template>
