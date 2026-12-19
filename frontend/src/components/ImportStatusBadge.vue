<script setup lang="ts">
import type { ImportStatus } from '../api/imports'

defineProps<{ status: ImportStatus }>()

const styles: Record<ImportStatus, { label: string; css: string }> = {
  completed: { label: 'Imported', css: 'badge-teal' },
  completed_with_errors: { label: 'Partly imported', css: 'badge-amber' },
  failed: { label: 'Not imported', css: 'badge-red' },
}
</script>

<template>
  <span class="badge badge-dot" :class="styles[status].css">{{ styles[status].label }}</span>
</template>
