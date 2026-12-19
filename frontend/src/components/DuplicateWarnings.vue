<script setup lang="ts">
import AppIcon from './AppIcon.vue'
import { RouterLink } from 'vue-router'
import type { DuplicateWarning } from '../api/finance'

defineProps<{ warnings: DuplicateWarning[]; kind: 'invoices' | 'payments'; saved: string }>()
</script>

<template>
  <div
    v-if="warnings.length"
    role="status"
    class="notice notice-warn"
  >
    <AppIcon name="alert" class="mt-0.5" />
    <div>
    <p class="font-medium">{{ saved }} was saved, but it looks like an existing record:</p>
    <ul class="mt-2 list-disc space-y-1 pl-5">
      <li v-for="warning in warnings" :key="warning.id">
        <RouterLink :to="`/${kind}/${warning.id}`" class="ref font-medium underline underline-offset-4">
          {{ warning.ref_code }}
        </RouterLink>
        — {{ warning.reason }}
      </li>
    </ul>
    <p class="mt-2 text-warn-text">
      Duplicates are kept so they can be investigated.
      <template v-if="kind === 'invoices'">Cancel this one if it was entered twice.</template>
    </p>
    </div>
  </div>
</template>
