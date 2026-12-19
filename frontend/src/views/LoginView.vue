<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError } from '../api/client'
import AppIcon from '../components/AppIcon.vue'
import AppLogo from '../components/AppLogo.vue'
import ErrorNote from '../components/ErrorNote.vue'
import ThemeSwitch from '../components/ThemeSwitch.vue'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const email = ref('')
const password = ref('')
const showPassword = ref(true) // shown first, as asked; the eye hides it
const showForgot = ref(false)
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
  <div class="login-page relative flex min-h-screen flex-col overflow-hidden">
    <header class="relative flex items-center justify-between p-5 sm:px-9 sm:py-6">
      <div class="flex items-center gap-3">
        <AppLogo class="!size-10" />
        <span class="font-display text-lg font-semibold">Financial Eye</span>
      </div>
      <ThemeSwitch />
    </header>

    <main class="relative flex flex-1 items-center justify-center px-4 pt-2 pb-12 sm:px-8">
      <div class="login-shell w-full max-w-[60rem] rounded-[2rem] border border-line p-4 sm:p-8 md:p-12">
        <div class="grid items-center gap-10 md:grid-cols-2 md:gap-12">
          <!-- the picture and the promise; left out on phones, where the form is what matters -->
          <section class="hidden md:block">
            <svg viewBox="0 0 390 307" class="block w-full rounded-3xl" aria-hidden="true">
              <defs>
                <linearGradient id="login-bg" x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0" style="stop-color: var(--c-illus-from)" />
                  <stop offset="1" style="stop-color: var(--c-illus-to)" />
                </linearGradient>
              </defs>
              <rect width="390" height="307" fill="url(#login-bg)" />
              <circle class="ill-ink ill-faint" cx="360" cy="30" r="72" />
              <circle class="ill-ink ill-faint" cx="26" cy="292" r="84" />
              <rect class="ill-ink" x="48" y="72" width="236" height="170" rx="18" />
              <rect class="ill-green ill-soft" x="70" y="94" width="62" height="9" rx="4.5" />
              <rect class="ill-green" x="70" y="113" width="118" height="15" rx="7.5" />
              <polygon class="ill-green ill-area" points="70,222 70,214 113,184 146,197 188,162 225,175 262,142 262,222" />
              <polyline class="ill-line" points="70,214 113,184 146,197 188,162 225,175 262,142" />
              <circle class="ill-green" cx="262" cy="142" r="6" />
              <circle class="ill-ink" cx="298" cy="50" r="43" />
              <circle class="ill-coin" cx="298" cy="50" r="37" />
              <circle class="ill-coin-edge" cx="298" cy="50" r="29" />
              <text x="298" y="62" text-anchor="middle" class="ill-rupee">₹</text>
              <rect class="ill-glass" x="226" y="216" width="136" height="58" rx="16" />
              <circle class="ill-mint" cx="251" cy="245" r="13" />
              <path class="ill-tick" d="M245 245.5l4.2 4.2 7.8-8.4" />
              <rect class="ill-ink" x="274" y="235" width="72" height="8" rx="4" />
              <rect class="ill-ink ill-half" x="274" y="250" width="42" height="7" rx="3.5" />
            </svg>
            <h2 class="mt-6 font-display text-2xl font-semibold tracking-tight">
              Every rupee, in clear sight.
            </h2>
            <p class="mt-2 max-w-sm text-base text-ink2">
              One calm place for your cash flow, spending and reports.
            </p>
          </section>

          <section class="login-card rounded-3xl bg-surface p-6 sm:p-8">
            <h1 class="font-display text-3xl font-semibold tracking-tight">Welcome back</h1>
            <p class="mt-1.5 text-base text-ink2">Sign in to see your numbers.</p>
            <p v-if="route.query.expired" role="status" class="notice notice-info mt-5">
              <AppIcon name="clock" class="mt-0.5" />
              Your session ended. Please sign in again.
            </p>

            <form class="mt-7 space-y-4" @submit.prevent="submit">
              <label class="login-field">
                <AppIcon name="user" :size="20" class="login-field-icon" />
                <input
                  v-model="email"
                  type="email"
                  autocomplete="username"
                  placeholder="Email ID"
                  aria-label="Email ID"
                  autofocus
                  required
                />
              </label>

              <label class="login-field">
                <AppIcon name="lock" :size="20" class="login-field-icon" />
                <input
                  v-model="password"
                  :type="showPassword ? 'text' : 'password'"
                  autocomplete="current-password"
                  placeholder="Password"
                  aria-label="Password"
                  required
                />
                <button
                  type="button"
                  class="btn-icon mr-2 shrink-0 self-center"
                  :aria-label="showPassword ? 'Hide the password' : 'Show the password'"
                  :title="showPassword ? 'Hide the password' : 'Show the password'"
                  @click.prevent="showPassword = !showPassword"
                >
                  <AppIcon :name="showPassword ? 'eyeOff' : 'eye'" />
                </button>
              </label>

              <div class="flex justify-end">
                <button
                  type="button"
                  class="link"
                  :aria-expanded="showForgot"
                  @click="showForgot = !showForgot"
                >
                  Forgot password?
                </button>
              </div>
              <p v-if="showForgot" role="status" class="notice notice-info">
                <AppIcon name="info" class="mt-0.5" />
                Passwords are reset by your administrator. Ask them to set a new one for you.
              </p>

              <ErrorNote v-if="error" :text="error" />

              <button type="submit" :disabled="busy" class="btn btn-primary login-submit !h-12 w-full !rounded-xl !text-base">
                {{ busy ? 'Signing in…' : 'Sign in' }}
              </button>
            </form>

            <p class="mt-5 flex items-center justify-center gap-2 text-center text-[0.8125rem] text-muted">
              <AppIcon name="lock" :size="15" class="shrink-0" />
              Invite-only workspace. Your session is encrypted.
            </p>
          </section>
        </div>
      </div>
    </main>
  </div>
</template>

<style scoped>
/* a light wash of the brand colour behind everything; tokens only */
.login-page {
  background:
    radial-gradient(60rem 36rem at 105% 105%, color-mix(in srgb, var(--c-customer) 10%, transparent), transparent),
    radial-gradient(50rem 30rem at -5% -10%, color-mix(in srgb, var(--c-brand) 9%, transparent), transparent),
    var(--c-page);
}
.login-shell {
  background: color-mix(in srgb, var(--c-brand) 7%, var(--c-surface));
  box-shadow: var(--shadow-3);
  animation: rise 0.4s ease-out;
}
@keyframes rise {
  from {
    opacity: 0;
    transform: translateY(10px);
  }
}
/* the form card has a thick tinted rim, as in the design */
.login-card {
  border: 8px solid color-mix(in srgb, var(--c-brand) 22%, var(--c-surface));
  box-shadow: var(--shadow-1);
}

.login-field {
  position: relative;
  display: flex;
  height: 3.5rem;
  align-items: stretch;
  border: 1px solid var(--c-line-strong);
  border-radius: 0.875rem;
  background: var(--c-subtle);
  transition:
    border-color 0.15s,
    box-shadow 0.15s,
    background-color 0.15s;
}
.login-field:hover {
  border-color: var(--c-muted);
}
.login-field:focus-within {
  border-color: var(--c-brand);
  background: var(--c-surface);
  box-shadow: 0 0 0 4px color-mix(in srgb, var(--c-brand) 16%, transparent);
}
.login-field-icon {
  position: absolute;
  top: 50%;
  left: 1rem;
  translate: 0 -50%;
  color: var(--c-muted);
  pointer-events: none;
  transition: color 0.15s;
}
.login-field:focus-within .login-field-icon {
  color: var(--c-brand);
}
.login-field input {
  min-width: 0;
  flex: 1;
  background: transparent;
  padding: 0 0.5rem 0 3rem;
  font-size: 1rem;
  color: var(--c-ink);
  outline: none;
}
.login-submit {
  box-shadow: 0 10px 22px -10px color-mix(in srgb, var(--c-brand) 70%, transparent);
}

/* ---------- the picture (colours are tokens: --c-illus-*, --c-coin*) ---------- */
.ill-ink {
  fill: var(--c-illus-ink);
}
.ill-faint {
  opacity: 0.09;
}
.ill-half {
  opacity: 0.6;
}
.ill-green {
  fill: var(--c-illus-from);
}
.ill-soft {
  opacity: 0.25;
}
.ill-area {
  opacity: 0.16;
}
.ill-line {
  fill: none;
  stroke: var(--c-illus-from);
  stroke-width: 3.5;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.ill-coin {
  fill: var(--c-coin);
}
.ill-coin-edge {
  fill: none;
  stroke: var(--c-coin-edge);
  stroke-width: 3;
}
.ill-rupee {
  fill: var(--c-coin-ink);
  font: 700 34px 'Segoe UI', system-ui, sans-serif;
}
.ill-glass {
  fill: var(--c-illus-ink);
  fill-opacity: 0.18;
  stroke: var(--c-illus-ink);
  stroke-opacity: 0.35;
}
.ill-mint {
  fill: var(--c-illus-ink);
  fill-opacity: 0.88;
}
.ill-tick {
  fill: none;
  stroke: var(--c-illus-from);
  stroke-width: 3;
  stroke-linecap: round;
  stroke-linejoin: round;
}
</style>
