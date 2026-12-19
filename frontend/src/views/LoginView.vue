<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError } from '../api/client'
import AppIcon from '../components/AppIcon.vue'
import AppLogo from '../components/AppLogo.vue'
import ErrorNote from '../components/ErrorNote.vue'
import ThemeSwitch from '../components/ThemeSwitch.vue'
import { useAuthStore } from '../stores/auth'
import type { IconName } from '../ui/icons'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const email = ref('')
const password = ref('')
const showPassword = ref(false)
const error = ref<string | null>(null)
const busy = ref(false)

/** Only follow redirects within this app, never to another site. */
function safeRedirect(value: unknown): string {
  return typeof value === 'string' && value.startsWith('/') && !value.startsWith('//')
    ? value
    : '/'
}

async function submit() {
  busy.value = true
  error.value = null
  try {
    await auth.login(email.value, password.value)
    await router.replace(safeRedirect(route.query.redirect))
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Sign-in failed'
  } finally {
    busy.value = false
  }
}

const points: { icon: IconName; title: string; text: string }[] = [
  {
    icon: 'sales',
    title: 'See where the money is',
    text: 'Sales, purchases, balances and what is overdue, for each company or all together.',
  },
  {
    icon: 'radar',
    title: 'Find what does not fit',
    text: 'Duplicates, unusual amounts and odd prices, each with its evidence.',
  },
  {
    icon: 'shield',
    title: 'Settle every case',
    text: 'Assign, note, attach and close, with a full history of who did what.',
  },
]
</script>

<template>
  <div class="grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
    <section
      class="relative hidden flex-col justify-between overflow-hidden bg-nav p-12 text-nav-text lg:flex xl:p-16"
    >
      <!-- the eye from the logo, as large quiet rings -->
      <svg
        viewBox="0 0 600 600"
        class="pointer-events-none absolute -right-64 -bottom-72 w-[44rem] text-nav-active"
        fill="none"
        stroke="currentColor"
        stroke-width="1.5"
        aria-hidden="true"
      >
        <circle v-for="r in [60, 110, 160, 210, 260]" :key="r" cx="300" cy="300" :r="r" />
        <path d="M10 300S110 130 300 130s290 170 290 170-100 170-290 170S10 300 10 300Z" />
      </svg>

      <div class="relative flex items-center gap-3">
        <AppLogo />
        <span class="font-display text-lg font-semibold text-white">Financial Eye</span>
      </div>
      <div class="relative max-w-lg">
        <h1 class="font-display text-4xl leading-tight font-semibold tracking-tight text-white">
          Every transaction, with a second pair of eyes.
        </h1>
        <ul class="mt-10 space-y-6">
          <li v-for="point in points" :key="point.title" class="flex gap-4">
            <span
              class="flex size-10 shrink-0 items-center justify-center rounded-xl bg-nav-active text-white"
            >
              <AppIcon :name="point.icon" :size="20" />
            </span>
            <span>
              <span class="block font-medium text-white">{{ point.title }}</span>
              <span class="block">{{ point.text }}</span>
            </span>
          </li>
        </ul>
      </div>
      <p class="relative text-nav-heading">A flag means “worth a look”, never a verdict.</p>
    </section>

    <section class="flex flex-col bg-surface">
      <div class="flex items-center justify-between p-6 lg:justify-end">
        <div class="flex items-center gap-3 lg:hidden">
          <AppLogo />
          <span class="font-display text-base font-semibold">Financial Eye</span>
        </div>
        <ThemeSwitch />
      </div>
      <div class="flex flex-1 items-center justify-center px-6 pb-24">
        <div class="w-full max-w-sm">
          <h2 class="font-display text-3xl font-semibold tracking-tight">Welcome back</h2>
          <p class="mt-2 text-base text-muted">Sign in to your workspace.</p>
          <p v-if="route.query.expired" role="status" class="notice notice-info mt-6">
            <AppIcon name="clock" class="mt-0.5" />
            Your session ended. Please sign in again.
          </p>

          <form class="mt-8 space-y-4" @submit.prevent="submit">
            <label class="float-field">
              <input
                v-model="email"
                type="email"
                autocomplete="username"
                placeholder="name@company.com"
                autofocus
                required
              />
              <span>Email address</span>
            </label>
            <div class="relative">
              <label class="float-field">
                <input
                  v-model="password"
                  :type="showPassword ? 'text' : 'password'"
                  autocomplete="current-password"
                  placeholder="Your password"
                  class="!pr-12"
                  required
                />
                <span>Password</span>
              </label>
              <button
                type="button"
                class="btn-icon absolute top-1/2 right-3 -translate-y-1/2"
                :aria-label="showPassword ? 'Hide the password' : 'Show the password'"
                :title="showPassword ? 'Hide the password' : 'Show the password'"
                @click="showPassword = !showPassword"
              >
                <AppIcon :name="showPassword ? 'eyeOff' : 'eye'" />
              </button>
            </div>

            <ErrorNote v-if="error" :text="error" />

            <button type="submit" :disabled="busy" class="btn btn-primary !h-12 w-full !text-base">
              {{ busy ? 'Signing in…' : 'Sign in' }}
            </button>
          </form>
          <p class="mt-6 text-center text-muted">
            No account yet? Ask your administrator to add you.
          </p>
        </div>
      </div>
    </section>
  </div>
</template>
