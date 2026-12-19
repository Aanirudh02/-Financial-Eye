<script setup lang="ts">
import AppIcon from './AppIcon.vue'

defineProps<{ placeholder: string; label: string }>()
const value = defineModel<string>({ required: true })
</script>

<template>
  <div class="relative">
    <AppIcon
      name="search"
      :size="16"
      class="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-muted"
    />
    <input
      v-model="value"
      type="search"
      maxlength="100"
      :placeholder="placeholder"
      :aria-label="label"
      class="input pl-9"
    />
  </div>
</template>
