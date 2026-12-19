<script setup lang="ts">
import AppIcon from './AppIcon.vue'

defineProps<{ text: string }>()
</script>

<template>
  <p role="alert" class="notice notice-error">
    <AppIcon name="alert" class="mt-0.5" />
    <span>{{ text }}</span>
  </p>
</template>
