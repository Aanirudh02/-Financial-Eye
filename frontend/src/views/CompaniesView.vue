<script setup lang="ts">
import AppIcon from '../components/AppIcon.vue'
import { computed, onMounted, ref } from 'vue'
import ErrorNote from '../components/ErrorNote.vue'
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
import { askConfirm, toast } from '../ui/feedback'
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
  try {
    await task()
    toast(done)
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

async function setActive(company: Company, active: boolean) {
  await updateCompany(company.id, { is_active: active })
  companies.value = await listCompanies()
  await auth.refresh()
}
function toggleActive(company: Company) {
  if (!company.is_active)
    return act(() => setActive(company, true), 'Company switched on.', 'Could not change the company')
  askConfirm({
    title: `Switch off ${company.name}?`,
    text: 'Its members will no longer see it. Nothing is deleted, and you can switch it on again.',
    action: 'Switch off',
    fallback: 'Could not change the company',
    run: async () => {
      await setActive(company, false)
      toast('Company switched off.')
    },
  })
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

function remove(member: Member) {
  if (!selected.value) return
  const { id, name } = selected.value
  askConfirm({
    title: `Remove ${member.email}?`,
    text: `This person can no longer open ${name}. Their notes and changes stay on record.`,
    action: 'Remove member',
    fallback: 'Could not remove the member',
    run: async () => {
      await removeMember(id, member.user_id)
      toast('Member removed.')
      await select(id)
      companies.value = await listCompanies()
      if (member.user_id === auth.user?.id) await auth.refresh()
    },
  })
}

onMounted(loadCompanies)
</script>

<template>
  <section class="space-y-5">
    <div>
      <h1 class="page-title">Companies</h1>
      <p class="page-note">
        Each company's customers, suppliers, invoices, payments and detection results are kept
        apart. A person can belong to several companies with a different role in each. Users are
        created by an administrator with a script; here you add them to companies.
      </p>
    </div>
    <ErrorNote v-if="error" :text="error" />

    <form
      v-if="auth.isSuperuser"
      class="card flex flex-wrap items-end gap-3 p-5"
      @submit.prevent="create"
    >
      <label class="field">
        <span class="field-label">Code</span>
        <input v-model="newCompany.code" required maxlength="32" placeholder="NORTH" class="input" />
      </label>
      <label class="field">
        <span class="field-label">Name</span>
        <input
          v-model="newCompany.name"
          required
          maxlength="200"
          placeholder="Northwind Electricals"
          class="input sm:w-72"
        />
      </label>
      <button type="submit" :disabled="busy" class="btn btn-primary">Create company</button>
    </form>

    <div class="grid items-start gap-4 lg:grid-cols-[1fr_2fr]">
      <div class="card overflow-hidden">
        <table class="table table-hover">
          <thead>
            <tr>
              <th>Company</th>
              <th class="num">Members</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="company in companies"
              :key="company.id"
              class="cursor-pointer"
              :class="company.id === selectedId ? 'bg-brand-soft' : ''"
              @click="select(company.id)"
            >
              <td>
                <button
                  type="button"
                  class="text-left font-medium"
                  :aria-current="company.id === selectedId ? 'true' : undefined"
                  @click.stop="select(company.id)"
                >
                  {{ company.name }}
                </button>
                <div class="font-mono text-xs text-muted">
                  {{ company.code }}
                  <span v-if="!company.is_active" class="ml-1 text-danger-text">switched off</span>
                </div>
              </td>
              <td class="num">{{ company.member_count }}</td>
            </tr>
            <tr v-if="companies.length === 0">
              <td colspan="2" class="text-center text-muted">No companies.</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="selected" class="card space-y-4 p-5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h2 class="card-title">Members of {{ selected.name }}</h2>
          <button
            v-if="auth.isSuperuser"
            type="button"
            :disabled="busy"
            class="btn"
            :class="selected.is_active ? 'btn-danger-quiet' : 'btn-secondary'"
            @click="toggleActive(selected)"
          >
            {{ selected.is_active ? 'Switch off' : 'Switch on' }}
          </button>
        </div>
        <div class="table-wrap mt-3"><table class="table table-flush">
          <thead>
            <tr>
              <th>Email</th>
              <th>Role</th>
              <th><span class="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="member in members" :key="member.user_id">
              <td>{{ member.email }}</td>
              <td>
                <select
                  :value="member.role"
                  :disabled="busy"
                  :aria-label="`Role of ${member.email}`"
                  class="input"
                  @change="setRole(member, ($event.target as HTMLSelectElement).value as Role)"
                >
                  <option v-for="r in roles" :key="r" :value="r">{{ r }} ({{ roleNotes[r] }})</option>
                </select>
              </td>
              <td class="actions">
                <button
                  type="button"
                  :disabled="busy"
                  class="btn-icon btn-icon-danger"
                  :aria-label="`Remove ${member.email}`"
                  title="Remove"
                  @click="remove(member)"
                >
                  <AppIcon name="trash" :size="17" />
                </button>
              </td>
            </tr>
          </tbody>
        </table></div>
        <form class="flex flex-wrap items-end gap-3 border-t border-line pt-4" @submit.prevent="add">
          <label class="field">
            <span class="field-label">Add a user by email</span>
            <input
              v-model="newMember.email"
              type="email"
              required
              placeholder="analyst@example.com"
              class="input sm:w-64"
            />
          </label>
          <label class="field">
            <span class="field-label">Role</span>
            <select v-model="newMember.role" class="input capitalize">
              <option v-for="r in roles" :key="r" :value="r">{{ r }}</option>
            </select>
          </label>
          <button type="submit" :disabled="busy" class="btn btn-primary">Add member</button>
        </form>
        <p class="text-xs text-muted">A company always keeps at least one admin.</p>
      </div>
    </div>
  </section>
</template>
