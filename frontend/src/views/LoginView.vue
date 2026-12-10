<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError } from '../api/client'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const email = ref('')
const password = ref('')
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
</script>

<template>
  <section class="mx-auto mt-12 max-w-sm rounded-lg border border-slate-200 bg-white p-6">
    <h2 class="text-lg font-medium">Sign in</h2>
    <p v-if="route.query.expired" class="mt-2 text-sm text-slate-600">
      Your session ended. Please sign in again.
    </p>

    <form class="mt-6 space-y-4" @submit.prevent="submit">
      <label class="block text-sm">
        <span class="text-slate-700">Email</span>
        <input
          v-model="email"
          type="email"
          autocomplete="username"
          required
          class="mt-1 w-full rounded border border-slate-300 px-3 py-2 focus:border-slate-500 focus:outline-none"
        />
      </label>
      <label class="block text-sm">
        <span class="text-slate-700">Password</span>
        <input
          v-model="password"
          type="password"
          autocomplete="current-password"
          required
          class="mt-1 w-full rounded border border-slate-300 px-3 py-2 focus:border-slate-500 focus:outline-none"
        />
      </label>

      <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

      <button
        type="submit"
        :disabled="busy"
        class="w-full rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
      >
        {{ busy ? 'Signing in…' : 'Sign in' }}
      </button>
    </form>
  </section>
</template>
