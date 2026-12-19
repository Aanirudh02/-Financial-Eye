<script setup lang="ts">
import type { IconName } from '../ui/icons'
import { setTheme, themeChoice, type ThemeChoice } from '../ui/theme'
import AppIcon from './AppIcon.vue'

const choices: { value: ThemeChoice; label: string; icon: IconName }[] = [
  { value: 'light', label: 'Light', icon: 'sun' },
  { value: 'system', label: 'Same as the device', icon: 'monitor' },
  { value: 'dark', label: 'Dark', icon: 'moon' },
]
</script>

<template>
  <div class="segmented" role="group" aria-label="Colour theme">
    <button
      v-for="choice in choices"
      :key="choice.value"
      type="button"
      class="!px-2"
      :aria-pressed="themeChoice === choice.value"
      :aria-label="choice.label"
      :title="choice.label"
      @click="setTheme(choice.value)"
    >
      <AppIcon :name="choice.icon" :size="16" />
    </button>
  </div>
</template>
