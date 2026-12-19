<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { ApiError, type Page } from '../api/client'
import { listParties, type Party, type PartyType } from '../api/parties'
import AppDialog from '../components/AppDialog.vue'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import ErrorNote from '../components/ErrorNote.vue'
import PaginationBar from '../components/PaginationBar.vue'
import PartyForm from '../components/PartyForm.vue'
import SearchInput from '../components/SearchInput.vue'
import SkeletonRows from '../components/SkeletonRows.vue'
import { useAuthStore } from '../stores/auth'
import { toast } from '../ui/feedback'
import { confirmDeleteParty } from '../ui/parties'

const auth = useAuthStore()

const type = ref<PartyType | undefined>(undefined)
const search = ref('')
const page = ref(1)
const pageSize = ref(25)
const result = ref<Page<Party> | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)

/** null: no dialog; 'new': create; a party: edit. */
const editing = ref<Party | 'new' | null>(null)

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
      page_size: pageSize.value,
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
watch(pageSize, () => {
  page.value = 1
  load()
})
onMounted(load)

function onSaved(party: Party) {
  toast(`${party.name} is saved.`)
  editing.value = null
  load()
}
function onDeleted() {
  // the last row of a page is gone: step back instead of showing an empty page
  if (result.value?.items.length === 1 && page.value > 1) page.value--
  else return load()
}

const tabs: { label: string; value: PartyType | undefined }[] = [
  { label: 'All', value: undefined },
  { label: 'Customers', value: 'customer' },
  { label: 'Suppliers', value: 'supplier' },
]
</script>

<template>
  <section class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h1 class="page-title">Customers and suppliers</h1>
      <button v-if="auth.canWrite" class="btn btn-primary" @click="editing = 'new'">
        <AppIcon name="plus" :size="16" /> Add party
      </button>
    </div>

    <ErrorNote v-if="error" :text="error" />

    <div class="card">
      <div class="flex flex-wrap items-center gap-3 border-b border-line px-5 py-4">
        <div class="segmented" role="tablist" aria-label="Type">
          <button
            v-for="tab in tabs"
            :key="tab.label"
            role="tab"
            :aria-selected="type === tab.value"
            @click="type = tab.value"
          >
            {{ tab.label }}
          </button>
        </div>
        <SearchInput
          v-model="search"
          class="max-w-md min-w-56 flex-1"
          placeholder="Name or code"
          label="Search name or code"
        />
      </div>

      <div class="table-wrap">
        <table class="table table-hover table-wide">
          <thead>
            <tr>
              <th>Name</th>
              <th>Type</th>
              <th>Tax ID</th>
              <th>Email</th>
              <th>Phone</th>
              <th v-if="auth.canWrite"><span class="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody :class="loading && result ? 'opacity-60' : ''">
            <tr v-for="party in result?.items ?? []" :key="party.id">
              <td>
                <RouterLink :to="`/parties/${party.id}`" class="link">{{ party.name }}</RouterLink>
                <span class="ref block text-xs text-muted">{{ party.code }}</span>
              </td>
              <td class="capitalize">{{ party.party_type }}</td>
              <td class="ref text-ink2">{{ party.tax_id ?? '—' }}</td>
              <td>{{ party.email ?? '—' }}</td>
              <td class="whitespace-nowrap">{{ party.phone ?? '—' }}</td>
              <td v-if="auth.canWrite" class="actions">
                <button
                  class="btn-icon"
                  :aria-label="`Edit ${party.name}`"
                  title="Edit"
                  @click="editing = party"
                >
                  <AppIcon name="edit" :size="17" />
                </button>
                <button
                  class="btn-icon btn-icon-danger"
                  :aria-label="`Delete ${party.name}`"
                  title="Delete"
                  @click="confirmDeleteParty(party, onDeleted)"
                >
                  <AppIcon name="trash" :size="17" />
                </button>
              </td>
            </tr>
            <SkeletonRows v-if="!result && loading" :columns="auth.canWrite ? 6 : 5" />
          </tbody>
        </table>
      </div>
      <EmptyState
        v-if="result && result.items.length === 0"
        icon="people"
        :title="search || type ? 'Nobody matches' : 'No customers or suppliers yet'"
        :text="search || type ? 'Try another name or code.' : 'Add one here, or import a file.'"
      />
      <PaginationBar
        v-if="result && result.total > 0"
        v-model:page="page"
        v-model:page-size="pageSize"
        :total="result.total"
      />
    </div>

    <AppDialog
      v-if="editing !== null"
      :title="editing === 'new' ? 'Add a customer or supplier' : `Edit ${editing.name}`"
      @close="editing = null"
    >
      <PartyForm
        :party="editing === 'new' ? undefined : editing"
        :default-type="type"
        @saved="onSaved"
        @cancel="editing = null"
      />
    </AppDialog>
  </section>
</template>
