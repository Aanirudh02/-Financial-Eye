<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ApiError } from '../api/client'
import {
  addMember,
  changeRole,
  createCompany,
  listCompanies,
  listMembers,
  removeMember,
  updateCompany,
  type Company,
  type Member,
} from '../api/companies'
import { useAuthStore, type Role } from '../stores/auth'

const auth = useAuthStore()
const roles: Role[] = ['admin', 'analyst', 'viewer']
const roleNotes: Record<Role, string> = {
  admin: 'everything, including members',
  analyst: 'reads and changes data',
  viewer: 'reads only',
}

const companies = ref<Company[]>([])
const selectedId = ref<number | null>(null)
const members = ref<Member[]>([])
const error = ref<string | null>(null)
const notice = ref<string | null>(null)
const busy = ref(false)

const selected = computed(() => companies.value.find((c) => c.id === selectedId.value) ?? null)

function fail(e: unknown, fallback: string) {
  error.value = e instanceof ApiError ? e.message : fallback
}

async function loadCompanies() {
  try {
    companies.value = await listCompanies()
    if (!selected.value && companies.value.length) await select(companies.value[0].id)
  } catch (e) {
    fail(e, 'Could not load companies')
  }
}

async function select(id: number) {
  selectedId.value = id
  error.value = null
  try {
    members.value = await listMembers(id)
  } catch (e) {
    fail(e, 'Could not load members')
  }
}

async function act(task: () => Promise<unknown>, done: string, fallback: string) {
  busy.value = true
  error.value = null
  notice.value = null
  try {
    await task()
    notice.value = done
  } catch (e) {
    fail(e, fallback)
  } finally {
    busy.value = false
  }
}

// ---------- create a company (superusers) ----------
const newCompany = ref({ code: '', name: '' })
async function create() {
  await act(
    async () => {
      const company = await createCompany(newCompany.value)
      newCompany.value = { code: '', name: '' }
      await auth.refresh() // the creator is its first admin
      companies.value = await listCompanies()
      await select(company.id)
    },
    'Company created. You are its admin; switch to it in the header.',
    'Could not create the company',
  )
}

async function toggleActive(company: Company) {
  const turnOff = company.is_active
  if (turnOff && !confirm(`Switch off ${company.name}? Its members will no longer see it.`)) return
  await act(
    async () => {
      await updateCompany(company.id, { is_active: !company.is_active })
      companies.value = await listCompanies()
      await auth.refresh()
    },
    turnOff ? 'Company switched off.' : 'Company switched on.',
    'Could not change the company',
  )
}

// ---------- members ----------
const newMember = ref<{ email: string; role: Role }>({ email: '', role: 'viewer' })
async function add() {
  if (!selected.value) return
  const id = selected.value.id
  await act(
    async () => {
      await addMember(id, newMember.value)
      newMember.value = { email: '', role: 'viewer' }
      await select(id)
      companies.value = await listCompanies()
    },
    'Member added.',
    'Could not add the member',
  )
}

async function setRole(member: Member, role: Role) {
  if (!selected.value) return
  const id = selected.value.id
  await act(
    async () => {
      await changeRole(id, member.user_id, role)
      await select(id)
      if (member.user_id === auth.user?.id) await auth.refresh()
    },
    'Role changed.',
    'Could not change the role',
  )
  if (error.value) await select(id) // put the menu back to the saved role
}

async function remove(member: Member) {
  if (!selected.value) return
  const id = selected.value.id
  if (!confirm(`Remove ${member.email} from ${selected.value.name}?`)) return
  await act(
    async () => {
      await removeMember(id, member.user_id)
      await select(id)
      companies.value = await listCompanies()
      if (member.user_id === auth.user?.id) await auth.refresh()
    },
    'Member removed.',
    'Could not remove the member',
  )
}

onMounted(loadCompanies)

const control =
  'rounded border border-slate-300 bg-white px-3 py-1.5 text-sm focus:border-slate-500 focus:outline-none'
const button =
  'rounded bg-slate-900 px-4 py-1.5 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50'
</script>

<template>
  <section class="space-y-6">
    <div>
      <h2 class="text-lg font-medium">Companies</h2>
      <p class="max-w-3xl text-sm text-slate-600">
        Each company's customers, suppliers, invoices, payments and detection results are kept
        apart. A person can belong to several companies with a different role in each. Users are
        created by an administrator with a script; here you add them to companies.
      </p>
    </div>
    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>
    <p v-if="notice" role="status" class="text-sm text-green-800">{{ notice }}</p>

    <form
      v-if="auth.isSuperuser"
      class="flex flex-wrap items-end gap-3 rounded-lg border border-slate-200 bg-white p-4"
      @submit.prevent="create"
    >
      <label class="flex flex-col gap-1 text-sm">
        Code
        <input v-model="newCompany.code" required maxlength="32" placeholder="NORTH" :class="control" />
      </label>
      <label class="flex flex-col gap-1 text-sm">
        Name
        <input
          v-model="newCompany.name"
          required
          maxlength="200"
          placeholder="Northwind Electricals"
          class="w-72"
          :class="control"
        />
      </label>
      <button type="submit" :disabled="busy" :class="button">Create company</button>
    </form>

    <div class="grid gap-4 lg:grid-cols-[1fr_2fr]">
      <div class="rounded-lg border border-slate-200 bg-white">
        <table class="w-full text-left text-sm">
          <thead class="border-b border-slate-200 bg-slate-50 text-slate-600">
            <tr>
              <th class="px-4 py-2 font-medium">Company</th>
              <th class="px-4 py-2 text-right font-medium">Members</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="company in companies"
              :key="company.id"
              class="cursor-pointer border-b border-slate-100 last:border-0 hover:bg-slate-50"
              :class="company.id === selectedId ? 'bg-slate-100' : ''"
              @click="select(company.id)"
            >
              <td class="px-4 py-2">
                <div class="font-medium">{{ company.name }}</div>
                <div class="font-mono text-xs text-slate-500">
                  {{ company.code }}
                  <span v-if="!company.is_active" class="ml-1 text-red-700">switched off</span>
                </div>
              </td>
              <td class="px-4 py-2 text-right tabular-nums">{{ company.member_count }}</td>
            </tr>
            <tr v-if="companies.length === 0">
              <td colspan="2" class="px-4 py-6 text-center text-slate-500">No companies.</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="selected" class="space-y-4 rounded-lg border border-slate-200 bg-white p-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="font-medium">Members of {{ selected.name }}</h3>
          <button
            v-if="auth.isSuperuser"
            type="button"
            :disabled="busy"
            class="rounded border px-3 py-1 text-sm disabled:opacity-50"
            :class="selected.is_active ? 'border-red-300 text-red-700 hover:bg-red-50' : 'border-slate-300'"
            @click="toggleActive(selected)"
          >
            {{ selected.is_active ? 'Switch off' : 'Switch on' }}
          </button>
        </div>
        <table class="w-full text-left text-sm">
          <thead class="text-slate-600">
            <tr>
              <th class="py-1 font-medium">Email</th>
              <th class="py-1 font-medium">Role</th>
              <th class="py-1"><span class="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="member in members" :key="member.user_id" class="border-t border-slate-100">
              <td class="py-1.5">{{ member.email }}</td>
              <td class="py-1.5">
                <select
                  :value="member.role"
                  :disabled="busy"
                  :aria-label="`Role of ${member.email}`"
                  :class="control"
                  @change="setRole(member, ($event.target as HTMLSelectElement).value as Role)"
                >
                  <option v-for="r in roles" :key="r" :value="r">{{ r }} ({{ roleNotes[r] }})</option>
                </select>
              </td>
              <td class="py-1.5 text-right">
                <button
                  type="button"
                  :disabled="busy"
                  class="text-sm text-red-700 underline disabled:opacity-50"
                  @click="remove(member)"
                >
                  Remove
                </button>
              </td>
            </tr>
          </tbody>
        </table>
        <form class="flex flex-wrap items-end gap-3 border-t border-slate-100 pt-4" @submit.prevent="add">
          <label class="flex flex-col gap-1 text-sm">
            Add a user by email
            <input
              v-model="newMember.email"
              type="email"
              required
              placeholder="analyst@example.com"
              class="w-64"
              :class="control"
            />
          </label>
          <label class="flex flex-col gap-1 text-sm">
            Role
            <select v-model="newMember.role" :class="control">
              <option v-for="r in roles" :key="r" :value="r">{{ r }}</option>
            </select>
          </label>
          <button type="submit" :disabled="busy" :class="button">Add member</button>
        </form>
        <p class="text-xs text-slate-500">A company always keeps at least one admin.</p>
      </div>
    </div>
  </section>
</template>
