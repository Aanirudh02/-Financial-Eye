import { computed, ref, watchEffect } from 'vue'

/** The same key is read in index.html, before the first paint. */
const KEY = 'financial-eye.theme'
export type ThemeChoice = 'light' | 'dark' | 'system'

const system = window.matchMedia('(prefers-color-scheme: dark)')
const systemDark = ref(system.matches)
system.addEventListener('change', (event) => (systemDark.value = event.matches))

function remembered(): ThemeChoice {
  try {
    const value = localStorage.getItem(KEY)
    return value === 'light' || value === 'dark' ? value : 'system'
  } catch {
    return 'system' // storage can be switched off in the browser
  }
}

/** "system" until the user picks a side; the pick is remembered on this device. */
export const themeChoice = ref<ThemeChoice>(remembered())
export const isDark = computed(() =>
  themeChoice.value === 'system' ? systemDark.value : themeChoice.value === 'dark',
)

// sync: anything reading the CSS colours after a change must see the new ones
watchEffect(() => document.documentElement.classList.toggle('dark', isDark.value), { flush: 'sync' })

export function setTheme(choice: ThemeChoice) {
  themeChoice.value = choice
  try {
    if (choice === 'system') localStorage.removeItem(KEY)
    else localStorage.setItem(KEY, choice)
  } catch {
    // the choice still holds until the page is closed
  }
}
