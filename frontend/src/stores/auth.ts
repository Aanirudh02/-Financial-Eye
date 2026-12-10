import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { apiGet, apiPost, tokenStore } from '../api/client'

export type Role = 'admin' | 'analyst' | 'viewer'

export interface User {
  id: number
  email: string
  role: Role
}

interface TokenResponse {
  access_token: string
  token_type: 'bearer'
  expires_in: number
}

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(null)

  const isSignedIn = computed(() => user.value !== null)
  const canWrite = computed(() => user.value?.role === 'admin' || user.value?.role === 'analyst')

  async function login(email: string, password: string) {
    const { access_token } = await apiPost<TokenResponse>('/auth/login', { email, password })
    tokenStore.set(access_token)
    user.value = await apiGet<User>('/auth/me')
  }

  /** Restores the user after a page reload, if the stored token is still valid. */
  async function restore(): Promise<boolean> {
    if (user.value) return true
    if (!tokenStore.get()) return false
    try {
      user.value = await apiGet<User>('/auth/me')
      return true
    } catch {
      tokenStore.clear()
      return false
    }
  }

  function logout() {
    tokenStore.clear()
    user.value = null
  }

  return { user, isSignedIn, canWrite, login, restore, logout }
})
