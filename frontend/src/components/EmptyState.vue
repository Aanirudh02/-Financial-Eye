<script setup lang="ts">
import type { IconName } from '../ui/icons'
import AppIcon from './AppIcon.vue'

defineProps<{ title: string; text?: string; icon?: IconName }>()
</script>

<template>
  <div class="flex flex-col items-center px-6 py-12 text-center">
    <span class="flex size-11 items-center justify-center rounded-xl bg-brand-soft text-link">
      <AppIcon :name="icon ?? 'inbox'" :size="22" />
    </span>
    <p class="mt-3 font-medium text-ink">{{ title }}</p>
    <p v-if="text" class="mt-1 max-w-sm text-muted">{{ text }}</p>
    <div v-if="$slots.default" class="mt-4"><slot /></div>
  </div>
</template>
