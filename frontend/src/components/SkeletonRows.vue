<script setup lang="ts">
/** Grey bars in the shape of the rows that are on their way. */
defineProps<{ columns: number; rows?: number }>()
const widths = ['60%', '80%', '45%', '70%', '55%']
</script>

<template>
  <tr v-for="row in rows ?? 8" :key="row" aria-hidden="true">
    <td v-for="column in columns" :key="column">
      <div class="skeleton h-4" :style="{ width: widths[(row + column) % widths.length] }" />
    </td>
  </tr>
</template>
