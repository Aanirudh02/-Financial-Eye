<script setup lang="ts">
import { ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { ApiError, type Page } from '../api/client'
import { autoMatch, listBankTransactions, type BankTransaction } from '../api/finance'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import ErrorNote from '../components/ErrorNote.vue'
import PaginationBar from '../components/PaginationBar.vue'
import SearchInput from '../components/SearchInput.vue'
import SkeletonRows from '../components/SkeletonRows.vue'
import { day, money } from '../format'
import { useAuthStore } from '../stores/auth'
import { toast } from '../ui/feedback'

const auth = useAuthStore()
const matched = ref<'' | 'true' | 'false'>('false')
const search = ref('')
const page = ref(1)
const pageSize = ref(25)
const result = ref<Page<BankTransaction> | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)

let requestId = 0
async function load() {
  const id = ++requestId
  loading.value = true
  error.value = null
  try {
    const data = await listBankTransactions({
      matched: matched.value === '' ? undefined : matched.value === 'true',
      q: search.value.trim() || undefined,
      page: page.value,
      page_size: pageSize.value,
    })
    if (id === requestId) result.value = data
  } catch (e) {
    if (id === requestId)
      error.value = e instanceof ApiError ? e.message : 'Could not load bank transactions'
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
watch(matched, () => {
  page.value = 1
  load()
})
watch(pageSize, () => {
  page.value = 1
  load()
})
watch(page, load, { immediate: true })

const matching = ref(false)

async function runAutoMatch() {
  matching.value = true
  error.value = null
  try {
    const outcome = await autoMatch()
    toast(
      `Matched ${outcome.matched} ${outcome.matched === 1 ? 'line' : 'lines'}. ` +
        `${outcome.still_unmatched} still unmatched.`,
    )
    await load()
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Auto-match failed'
  } finally {
    matching.value = false
  }
}

const tabs = [
  { label: 'Unmatched', value: 'false' },
  { label: 'Matched', value: 'true' },
  { label: 'All', value: '' },
] as const
</script>

<template>
  <section class="space-y-5">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 class="page-title">Bank statement</h1>
        <p class="page-note">
          Auto-match links a bank line to a recorded payment with the same direction and amount, dated
          from 2 days before to 5 days after the payment. A matching reference decides between
          candidates. Lines that could match more than one payment are left for you.
        </p>
      </div>
      <button v-if="auth.canWrite" :disabled="matching" class="btn btn-primary" @click="runAutoMatch">
        <AppIcon name="link" :size="16" />
        {{ matching ? 'Matching…' : 'Auto-match to payments' }}
      </button>
    </div>

    <ErrorNote v-if="error" :text="error" />

    <div class="card">
      <div class="flex flex-wrap items-center gap-3 border-b border-line px-5 py-4">
        <div class="segmented" role="tablist" aria-label="Matched or not">
          <button
            v-for="tab in tabs"
            :key="tab.label"
            role="tab"
            :aria-selected="matched === tab.value"
            @click="matched = tab.value"
          >
            {{ tab.label }}
          </button>
        </div>
        <SearchInput
          v-model="search"
          class="max-w-md min-w-56 flex-1"
          placeholder="Description or reference"
          label="Search description or reference"
        />
      </div>

      <div class="table-wrap">
        <table class="table table-hover table-wide">
          <thead>
            <tr>
              <th>Line</th>
              <th>Date</th>
              <th>Description</th>
              <th>Reference</th>
              <th class="num">In</th>
              <th class="num">Out</th>
              <th>Payment</th>
            </tr>
          </thead>
          <tbody :class="loading && result ? 'opacity-60' : ''">
            <tr v-for="line in result?.items ?? []" :key="line.id">
              <td class="ref text-muted">{{ line.ref_code }}</td>
              <td class="whitespace-nowrap">{{ day(line.txn_date) }}</td>
              <td>{{ line.description ?? '—' }}</td>
              <td class="ref text-ink2">{{ line.external_reference ?? '—' }}</td>
              <td class="num font-medium">{{ line.direction === 'in' ? money(line.amount) : '' }}</td>
              <td class="num font-medium">{{ line.direction === 'out' ? money(line.amount) : '' }}</td>
              <td>
                <RouterLink
                  v-if="line.matched_payment"
                  :to="`/payments/${line.matched_payment.id}`"
                  class="link ref"
                >
                  {{ line.matched_payment.ref_code }}
                </RouterLink>
                <span v-else class="text-muted">—</span>
              </td>
            </tr>
            <SkeletonRows v-if="!result && loading" :columns="7" />
          </tbody>
        </table>
      </div>
      <EmptyState
        v-if="result && result.items.length === 0"
        :icon="matched === 'false' && !search ? 'check' : 'bank'"
        :title="matched === 'false' && !search ? 'No unmatched lines' : 'No bank lines match'"
        :text="
          matched === 'false' && !search
            ? 'Every bank line is matched, or no statement has been imported yet.'
            : undefined
        "
      />
      <PaginationBar
        v-if="result && result.total > 0"
        v-model:page="page"
        v-model:page-size="pageSize"
        :total="result.total"
      />
    </div>
  </section>
</template>
