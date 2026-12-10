<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { ApiError, type Page } from '../api/client'
import { listParties, type Party, type PartyType } from '../api/parties'
import PartyForm from '../components/PartyForm.vue'
import { useAuthStore } from '../stores/auth'

const PAGE_SIZE = 25

const auth = useAuthStore()

const type = ref<PartyType | undefined>(undefined)
const search = ref('')
const page = ref(1)
const result = ref<Page<Party> | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)

/** null: no form; 'new': create form; a party: edit form. */
const editing = ref<Party | 'new' | null>(null)

const pageCount = computed(() =>
  result.value ? Math.max(1, Math.ceil(result.value.total / PAGE_SIZE)) : 1,
)

let requestId = 0
async function load() {
  const id = ++requestId // ignore responses that arrive after a newer request
  loading.value = true
  error.value = null
  try {
    const data = await listParties({
      type: type.value,
      q: search.value.trim() || undefined,
      page: page.value,
      page_size: PAGE_SIZE,
    })
    if (id === requestId) result.value = data
  } catch (e) {
    if (id === requestId) error.value = e instanceof ApiError ? e.message : 'Could not load parties'
  } finally {
    if (id === requestId) loading.value = false
  }
}

let searchTimer: ReturnType<typeof setTimeout> | undefined
watch(search, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    page.value = 1
    load()
  }, 300)
})
watch(type, () => {
  page.value = 1
  load()
})
watch(page, load)
onMounted(load)

function onSaved() {
  editing.value = null
  load()
}

const tabs: { label: string; value: PartyType | undefined }[] = [
  { label: 'All', value: undefined },
  { label: 'Customers', value: 'customer' },
  { label: 'Suppliers', value: 'supplier' },
]
</script>

<template>
  <section class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h2 class="text-lg font-medium">Customers and suppliers</h2>
      <button
        v-if="auth.canWrite && editing === null"
        class="rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700"
        @click="editing = 'new'"
      >
        Add party
      </button>
    </div>

    <PartyForm
      v-if="editing !== null"
      :key="editing === 'new' ? 'new' : editing.id"
      :party="editing === 'new' ? undefined : editing"
      :default-type="type"
      @saved="onSaved"
      @cancel="editing = null"
    />

    <div class="flex flex-wrap items-center gap-3">
      <div class="flex rounded border border-slate-300 bg-white text-sm" role="tablist">
        <button
          v-for="tab in tabs"
          :key="tab.label"
          role="tab"
          :aria-selected="type === tab.value"
          class="px-3 py-1.5 first:rounded-l last:rounded-r"
          :class="type === tab.value ? 'bg-slate-900 text-white' : 'hover:bg-slate-50'"
          @click="type = tab.value"
        >
          {{ tab.label }}
        </button>
      </div>
      <input
        v-model="search"
        type="search"
        placeholder="Search name or code"
        aria-label="Search name or code"
        class="w-64 rounded border border-slate-300 px-3 py-1.5 text-sm focus:border-slate-500 focus:outline-none"
      />
    </div>

    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <div class="overflow-x-auto rounded-lg border border-slate-200 bg-white">
      <table class="w-full text-left text-sm">
        <thead class="border-b border-slate-200 bg-slate-50 text-slate-600">
          <tr>
            <th class="px-4 py-2 font-medium">Code</th>
            <th class="px-4 py-2 font-medium">Name</th>
            <th class="px-4 py-2 font-medium">Type</th>
            <th class="px-4 py-2 font-medium">Tax ID</th>
            <th class="px-4 py-2 font-medium">Email</th>
            <th class="px-4 py-2 font-medium">Phone</th>
            <th v-if="auth.canWrite" class="px-4 py-2"><span class="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="party in result?.items ?? []"
            :key="party.id"
            class="border-b border-slate-100 last:border-0"
          >
            <td class="px-4 py-2 font-mono">{{ party.code }}</td>
            <td class="px-4 py-2">
              <RouterLink :to="`/parties/${party.id}`" class="underline">{{ party.name }}</RouterLink>
            </td>
            <td class="px-4 py-2 capitalize">{{ party.party_type }}</td>
            <td class="px-4 py-2">{{ party.tax_id ?? '—' }}</td>
            <td class="px-4 py-2">{{ party.email ?? '—' }}</td>
            <td class="px-4 py-2">{{ party.phone ?? '—' }}</td>
            <td v-if="auth.canWrite" class="px-4 py-2 text-right">
              <button class="text-slate-700 underline hover:text-slate-900" @click="editing = party">
                Edit
              </button>
            </td>
          </tr>
          <tr v-if="result && result.items.length === 0">
            <td colspan="7" class="px-4 py-8 text-center text-slate-500">
              {{ search || type ? 'No parties match.' : 'No parties yet.' }}
            </td>
          </tr>
          <tr v-if="!result && loading">
            <td colspan="7" class="px-4 py-8 text-center text-slate-500">Loading…</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="result && result.total > 0" class="flex items-center justify-between text-sm">
      <span class="text-slate-600">{{ result.total }} {{ result.total === 1 ? 'party' : 'parties' }}</span>
      <div class="flex items-center gap-2">
        <button
          :disabled="page <= 1"
          class="rounded border border-slate-300 px-3 py-1 disabled:opacity-40"
          @click="page--"
        >
          Previous
        </button>
        <span>Page {{ page }} of {{ pageCount }}</span>
        <button
          :disabled="page >= pageCount"
          class="rounded border border-slate-300 px-3 py-1 disabled:opacity-40"
          @click="page++"
        >
          Next
        </button>
      </div>
    </div>
  </section>
</template>
