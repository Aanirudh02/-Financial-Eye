<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
</script>

<template>
  <section class="mx-auto max-w-xl space-y-3 rounded-lg border border-slate-200 bg-white p-6">
    <h2 class="text-lg font-medium">No company yet</h2>
    <template v-if="auth.company">
      <p class="text-sm text-slate-600">You are working in {{ auth.company.name }}.</p>
      <RouterLink to="/" class="text-sm underline">Go to the dashboard</RouterLink>
    </template>
    <template v-else>
      <p class="text-sm text-slate-600">
        Your account is not a member of any company, so there is no data to show. Ask an admin of
        your company to add {{ auth.user?.email }} as a member.
      </p>
      <RouterLink
        v-if="auth.isSuperuser"
        to="/companies"
        class="inline-block rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700"
      >
        Create a company
      </RouterLink>
    </template>
  </section>
</template>
