import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { apiGet, apiPost, companyStore, tokenStore } from '../api/client'

export type Role = 'admin' | 'analyst' | 'viewer'

export interface MyCompany {
  id: number
  code: string
  name: string
  role: Role
}

export interface User {
  id: number
  email: string
  is_superuser: boolean
  companies: MyCompany[]
}

interface TokenResponse {
  access_token: string
  token_type: 'bearer'
  expires_in: number
}

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(null)
  const companyId = ref<number | null>(null)

  const isSignedIn = computed(() => user.value !== null)
  const companies = computed(() => user.value?.companies ?? [])
  const company = computed(() => companies.value.find((c) => c.id === companyId.value) ?? null)
  /** The role in the current company: roles differ from company to company. */
  const role = computed<Role | null>(() => company.value?.role ?? null)
  const canWrite = computed(() => role.value === 'admin' || role.value === 'analyst')
  const isSuperuser = computed(() => user.value?.is_superuser ?? false)
  const canManageCompanies = computed(
    () => isSuperuser.value || companies.value.some((c) => c.role === 'admin'),
  )

  /** Keeps the remembered company if the user still belongs to it, else takes the first. */
  function settleCompany() {
    const remembered = Number(companyStore.get())
    const chosen = companies.value.find((c) => c.id === remembered) ?? companies.value[0]
    if (chosen) chooseCompany(chosen.id)
    else {
      companyStore.clear()
      companyId.value = null
    }
  }

  function chooseCompany(id: number) {
    companyStore.set(id)
    companyId.value = id
  }

  async function login(email: string, password: string) {
    const { access_token } = await apiPost<TokenResponse>('/auth/login', { email, password })
    tokenStore.set(access_token)
    user.value = await apiGet<User>('/auth/me')
    settleCompany()
  }

  /** Restores the user after a page reload, if the stored token is still valid. */
  async function restore(): Promise<boolean> {
    if (user.value) return true
    if (!tokenStore.get()) return false
    try {
      user.value = await apiGet<User>('/auth/me')
      settleCompany()
      return true
    } catch {
      tokenStore.clear()
      return false
    }
  }

  /** Reloads the user's companies, e.g. after creating one or changing members. */
  async function refresh() {
    user.value = await apiGet<User>('/auth/me')
    settleCompany()
  }

  function logout() {
    tokenStore.clear()
    companyStore.clear()
    user.value = null
    companyId.value = null
  }

  return {
    user,
    companies,
    company,
    role,
    isSignedIn,
    canWrite,
    isSuperuser,
    canManageCompanies,
    chooseCompany,
    login,
    restore,
    refresh,
    logout,
  }
})
