<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { apiGet } from '../api/client'

type State = 'checking' | 'connected' | 'unreachable'

const api = ref<State>('checking')
const database = ref<State>('checking')

async function check(path: string): Promise<State> {
  try {
    await apiGet(path)
    return 'connected'
  } catch {
    return 'unreachable'
  }
}

onMounted(async () => {
  api.value = await check('/health')
  database.value = await check('/health/db')
})
</script>

<template>
  <section class="rounded-lg border border-slate-200 bg-white p-6">
    <h2 class="font-medium">System status</h2>
    <dl class="mt-4 grid grid-cols-2 gap-2 text-sm">
      <dt class="text-slate-500">API</dt>
      <dd>{{ api }}</dd>
      <dt class="text-slate-500">Database</dt>
      <dd>{{ database }}</dd>
    </dl>
  </section>
</template>
