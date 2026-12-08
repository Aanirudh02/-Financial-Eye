<script setup lang="ts">
import { RouterView } from 'vue-router'
</script>

<template>
  <div class="min-h-screen bg-slate-50 text-slate-900">
    <header class="border-b border-slate-200 bg-white px-6 py-4">
      <h1 class="text-lg font-semibold">Financial Eye</h1>
    </header>
    <main class="mx-auto max-w-4xl p-6">
      <RouterView />
    </main>
  </div>
</template>
