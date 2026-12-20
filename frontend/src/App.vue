<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import AppIcon from './components/AppIcon.vue'
import AppLogo from './components/AppLogo.vue'
import FeedbackHost from './components/FeedbackHost.vue'
import ThemeSwitch from './components/ThemeSwitch.vue'
import { useAuthStore } from './stores/auth'
import type { IconName } from './ui/icons'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

interface NavLink {
  to: string
  label: string
  icon: IconName
}
const groups = computed<{ title: string; links: NavLink[] }[]>(() => [
  {
    title: 'Overview',
    links: [
      { to: '/', label: 'Dashboard', icon: 'dashboard' },
      { to: '/forecast', label: 'Forecast', icon: 'sales' },
      { to: '/reports', label: 'Reports', icon: 'report' },
      { to: '/assistant', label: 'Assistant', icon: 'chat' },
    ],
  },
  {
    title: 'Records',
    links: [
      { to: '/invoices', label: 'Invoices', icon: 'invoice' },
      { to: '/payments', label: 'Payments', icon: 'payment' },
      { to: '/bank', label: 'Bank', icon: 'bank' },
      { to: '/parties', label: 'Customers and suppliers', icon: 'people' },
    ],
  },
  {
    title: 'Review',
    links: [
      { to: '/investigation', label: 'Investigation', icon: 'shield' },
      { to: '/detection', label: 'Detection', icon: 'radar' },
    ],
  },
  {
    title: 'Set up',
    links: [
      { to: '/import', label: 'Import', icon: 'upload' },
      ...(auth.canManageCompanies
        ? [{ to: '/companies', label: 'Companies', icon: 'building' as const }]
        : []),
    ],
  },
])
const isCurrent = (to: string) =>
  to === '/' ? route.path === '/' : route.path === to || route.path.startsWith(`${to}/`)

// ---------- the menu on small screens ----------
const menuOpen = ref(false)
watch(() => route.fullPath, () => (menuOpen.value = false))
const onKey = (event: KeyboardEvent) => {
  if (event.key === 'Escape') menuOpen.value = false
}
onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))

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
  <RouterView v-if="route.meta.public" />

  <div v-else-if="auth.user" class="min-h-screen lg:pl-64 print:pl-0">
    <a
      href="#main"
      class="btn btn-primary app-chrome sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50"
    >
      Skip to the page
    </a>

    <div
      v-if="menuOpen"
      class="app-chrome fixed inset-0 z-30 bg-black/50 lg:hidden"
      @click="menuOpen = false"
    />
    <aside
      class="app-chrome fixed inset-y-0 left-0 z-40 flex w-64 flex-col bg-nav text-nav-text duration-200 max-lg:transition-[transform,visibility] lg:visible lg:translate-x-0"
      :class="menuOpen ? 'translate-x-0' : 'invisible -translate-x-full'"
    >
      <div class="flex h-16 items-center justify-between px-5">
        <RouterLink to="/" class="flex items-center gap-3 outline-offset-4 focus-visible:outline-white">
          <AppLogo />
          <span class="font-display text-base font-semibold text-white">Financial Eye</span>
        </RouterLink>
        <button class="p-1 lg:hidden" aria-label="Close the menu" @click="menuOpen = false">
          <AppIcon name="close" />
        </button>
      </div>

      <nav v-if="auth.company" aria-label="Main" class="flex-1 space-y-5 overflow-y-auto px-3 py-3">
        <div v-for="group in groups" :key="group.title">
          <p class="px-3 pb-1.5 text-xs font-medium text-nav-heading">{{ group.title }}</p>
          <RouterLink
            v-for="link in group.links"
            :key="link.to"
            :to="link.to"
            :aria-current="isCurrent(link.to) ? 'page' : undefined"
            class="mb-0.5 flex h-9 items-center gap-3 rounded-lg px-3 font-medium transition-colors duration-150 focus-visible:outline-white"
            :class="isCurrent(link.to) ? 'bg-nav-active text-white' : 'hover:bg-nav-active/50 hover:text-white'"
          >
            <AppIcon :name="link.icon" />
            {{ link.label }}
          </RouterLink>
        </div>
      </nav>
      <div v-else class="flex-1" />

      <div class="flex items-center gap-3 border-t border-nav-line px-4 py-3">
        <span
          class="flex size-9 shrink-0 items-center justify-center rounded-full bg-nav-active font-semibold text-white uppercase"
          aria-hidden="true"
        >
          {{ auth.user.email[0] }}
        </span>
        <div class="min-w-0 flex-1 leading-tight">
          <p class="truncate font-medium text-white" :title="auth.user.email">{{ auth.user.email }}</p>
          <p v-if="auth.role" class="text-xs capitalize" title="Your role in this company">
            {{ auth.role }}
          </p>
        </div>
        <button
          class="rounded-lg p-2 transition-colors hover:bg-nav-active hover:text-white focus-visible:outline-white"
          aria-label="Sign out"
          title="Sign out"
          @click="signOut"
        >
          <AppIcon name="logout" />
        </button>
      </div>
    </aside>

    <header
      class="app-chrome sticky top-0 z-20 flex h-16 items-center justify-between gap-3 border-b border-line bg-surface/90 px-4 backdrop-blur sm:px-8"
    >
      <div class="flex min-w-0 items-center gap-3">
        <button
          class="btn-icon lg:hidden"
          aria-label="Open the menu"
          :aria-expanded="menuOpen"
          @click="menuOpen = true"
        >
          <AppIcon name="menu" :size="20" />
        </button>
        <AppIcon v-if="auth.company" name="building" class="hidden text-muted sm:block" />
        <select
          v-if="auth.companies.length > 1"
          :value="auth.company?.id"
          aria-label="Company"
          class="input input-auto max-w-64 font-medium"
          @change="switchCompany"
        >
          <option v-for="c in auth.companies" :key="c.id" :value="c.id">{{ c.name }}</option>
        </select>
        <span v-else-if="auth.company" class="truncate font-medium">{{ auth.company.name }}</span>
      </div>
      <ThemeSwitch />
    </header>

    <main id="main" class="app-main mx-auto max-w-7xl px-4 py-6 sm:px-8 sm:py-8">
      <RouterView :key="auth.company?.id ?? 'no-company'" />
    </main>
  </div>

  <FeedbackHost />
</template>
