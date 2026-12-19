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
    return value === 'dark' || value === 'system' ? value : 'light'
  } catch {
    return 'light' // storage can be switched off in the browser
  }
}

/** Light until the user picks another; the pick (including "same as the device") is remembered
 * on this device. */
export const themeChoice = ref<ThemeChoice>(remembered())
export const isDark = computed(() =>
  themeChoice.value === 'system' ? systemDark.value : themeChoice.value === 'dark',
)

// sync: anything reading the CSS colours after a change must see the new ones
watchEffect(() => document.documentElement.classList.toggle('dark', isDark.value), { flush: 'sync' })

export function setTheme(choice: ThemeChoice) {
  themeChoice.value = choice
  try {
    localStorage.setItem(KEY, choice)
  } catch {
    // the choice still holds until the page is closed
  }
}
