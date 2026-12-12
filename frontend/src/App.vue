<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, RouterView, useRouter } from 'vue-router'
import { useAuthStore } from './stores/auth'

const auth = useAuthStore()
const router = useRouter()

const links = computed(() => [
  { to: '/', label: 'Dashboard', exact: true },
  { to: '/invoices', label: 'Invoices', exact: false },
  { to: '/payments', label: 'Payments', exact: false },
  { to: '/bank', label: 'Bank', exact: false },
  { to: '/investigation', label: 'Investigation', exact: false },
  { to: '/detection', label: 'Detection', exact: false },
  { to: '/assistant', label: 'Assistant', exact: false },
  { to: '/parties', label: 'Customers and suppliers', exact: false },
  { to: '/import', label: 'Import', exact: false },
  ...(auth.canManageCompanies ? [{ to: '/companies', label: 'Companies', exact: false }] : []),
])

/** Every page is rebuilt for the new company, so nothing from the old one stays on screen. */
async function switchCompany(event: Event) {
  auth.chooseCompany(Number((event.target as HTMLSelectElement).value))
  await router.push({ name: 'home' })
}

async function signOut() {
  auth.logout()
  await router.replace({ name: 'login' })
}
</script>

<template>
  <div class="min-h-screen bg-slate-50 text-slate-900">
    <header
      class="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-6 py-4"
    >
      <div class="flex flex-wrap items-center gap-x-8 gap-y-2">
        <h1 class="text-lg font-semibold">Financial Eye</h1>
        <nav v-if="auth.user && auth.company" class="flex flex-wrap gap-4 text-sm">
          <RouterLink
            v-for="link in links"
            :key="link.to"
            :to="link.to"
            class="text-slate-600 hover:text-slate-900"
            :exact-active-class="link.exact ? 'font-medium text-slate-900' : ''"
            :active-class="link.exact ? '' : 'font-medium text-slate-900'"
          >
            {{ link.label }}
          </RouterLink>
        </nav>
      </div>
      <div v-if="auth.user" class="flex flex-wrap items-center gap-4 text-sm">
        <label v-if="auth.companies.length > 1" class="flex items-center gap-2">
          <span class="text-slate-600">Company</span>
          <select
            :value="auth.company?.id"
            class="rounded border border-slate-300 bg-white px-2 py-1 text-sm"
            @change="switchCompany"
          >
            <option v-for="c in auth.companies" :key="c.id" :value="c.id">{{ c.name }}</option>
          </select>
        </label>
        <span v-else-if="auth.company" class="font-medium">{{ auth.company.name }}</span>
        <span class="text-slate-600">
          {{ auth.user.email }}
          <span
            v-if="auth.role"
            class="ml-1 rounded bg-slate-100 px-2 py-0.5 text-xs"
            title="Your role in this company"
          >
            {{ auth.role }}
          </span>
        </span>
        <button class="text-slate-700 underline hover:text-slate-900" @click="signOut">
          Sign out
        </button>
      </div>
    </header>
    <main class="mx-auto max-w-6xl p-6">
      <RouterView :key="auth.company?.id ?? 'no-company'" />
    </main>
  </div>
</template>
