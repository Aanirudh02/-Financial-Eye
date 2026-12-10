<script setup lang="ts">
import { RouterLink, RouterView, useRouter } from 'vue-router'
import { useAuthStore } from './stores/auth'

const auth = useAuthStore()
const router = useRouter()

const links = [
  { to: '/', label: 'Dashboard', exact: true },
  { to: '/invoices', label: 'Invoices', exact: false },
  { to: '/payments', label: 'Payments', exact: false },
  { to: '/bank', label: 'Bank', exact: false },
  { to: '/detection', label: 'Detection', exact: false },
  { to: '/parties', label: 'Customers and suppliers', exact: false },
  { to: '/import', label: 'Import', exact: false },
]

async function signOut() {
  auth.logout()
  await router.replace({ name: 'login' })
}
</script>

<template>
  <div class="min-h-screen bg-slate-50 text-slate-900">
    <header class="flex items-center justify-between border-b border-slate-200 bg-white px-6 py-4">
      <div class="flex items-center gap-8">
        <h1 class="text-lg font-semibold">Financial Eye</h1>
        <nav v-if="auth.user" class="flex flex-wrap gap-4 text-sm">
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
      <div v-if="auth.user" class="flex items-center gap-4 text-sm">
        <span class="text-slate-600">
          {{ auth.user.email }}
          <span class="ml-1 rounded bg-slate-100 px-2 py-0.5 text-xs">{{ auth.user.role }}</span>
        </span>
        <button class="text-slate-700 underline hover:text-slate-900" @click="signOut">
          Sign out
        </button>
      </div>
    </header>
    <main class="mx-auto max-w-6xl p-6">
      <RouterView />
    </main>
  </div>
</template>
