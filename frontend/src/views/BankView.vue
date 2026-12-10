<script setup lang="ts">
import { ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { ApiError, type Page } from '../api/client'
import { autoMatch, listBankTransactions, type BankTransaction } from '../api/finance'
import PagerBar from '../components/PagerBar.vue'
import { day, money } from '../format'
import { useAuthStore } from '../stores/auth'

const PAGE_SIZE = 25

const auth = useAuthStore()
const matched = ref<'' | 'true' | 'false'>('false')
const search = ref('')
const page = ref(1)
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
      page_size: PAGE_SIZE,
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
watch(page, load, { immediate: true })

const matching = ref(false)
const matchResult = ref<string | null>(null)

async function runAutoMatch() {
  matching.value = true
  matchResult.value = null
  error.value = null
  try {
    const outcome = await autoMatch()
    matchResult.value =
      `Matched ${outcome.matched} ${outcome.matched === 1 ? 'line' : 'lines'}. ` +
      `${outcome.still_unmatched} still unmatched.`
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
  <section class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h2 class="text-lg font-medium">Bank statement</h2>
      <button
        v-if="auth.canWrite"
        :disabled="matching"
        class="rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
        @click="runAutoMatch"
      >
        {{ matching ? 'Matching…' : 'Auto-match to payments' }}
      </button>
    </div>
    <p class="text-sm text-slate-600">
      Auto-match links a bank line to a recorded payment with the same direction and amount, dated
      from 2 days before to 5 days after the payment. A matching reference decides between
      candidates. Lines that could match more than one payment are left for you.
    </p>
    <p v-if="matchResult" role="status" class="text-sm text-green-800">{{ matchResult }}</p>

    <div class="flex flex-wrap items-center gap-3">
      <div class="flex rounded border border-slate-300 bg-white text-sm" role="tablist">
        <button
          v-for="tab in tabs"
          :key="tab.label"
          role="tab"
          :aria-selected="matched === tab.value"
          class="px-3 py-1.5 first:rounded-l last:rounded-r"
          :class="matched === tab.value ? 'bg-slate-900 text-white' : 'hover:bg-slate-50'"
          @click="matched = tab.value"
        >
          {{ tab.label }}
        </button>
      </div>
      <input
        v-model="search"
        type="search"
        placeholder="Description or reference"
        aria-label="Search description or reference"
        class="w-64 rounded border border-slate-300 px-3 py-1.5 text-sm focus:border-slate-500 focus:outline-none"
      />
    </div>

    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <div class="overflow-x-auto rounded-lg border border-slate-200 bg-white">
      <table class="w-full text-left text-sm">
        <thead class="border-b border-slate-200 bg-slate-50 text-slate-600">
          <tr>
            <th class="px-4 py-2 font-medium">Line</th>
            <th class="px-4 py-2 font-medium">Date</th>
            <th class="px-4 py-2 font-medium">Description</th>
            <th class="px-4 py-2 font-medium">Reference</th>
            <th class="px-4 py-2 text-right font-medium">In</th>
            <th class="px-4 py-2 text-right font-medium">Out</th>
            <th class="px-4 py-2 font-medium">Payment</th>
          </tr>
        </thead>
        <tbody class="tabular-nums">
          <tr
            v-for="line in result?.items ?? []"
            :key="line.id"
            class="border-b border-slate-100 last:border-0"
          >
            <td class="px-4 py-2 font-mono text-xs">{{ line.ref_code }}</td>
            <td class="px-4 py-2 whitespace-nowrap">{{ day(line.txn_date) }}</td>
            <td class="px-4 py-2">{{ line.description ?? '—' }}</td>
            <td class="px-4 py-2 font-mono text-xs">{{ line.external_reference ?? '—' }}</td>
            <td class="px-4 py-2 text-right">
              {{ line.direction === 'in' ? money(line.amount) : '' }}
            </td>
            <td class="px-4 py-2 text-right">
              {{ line.direction === 'out' ? money(line.amount) : '' }}
            </td>
            <td class="px-4 py-2 font-mono">
              <RouterLink
                v-if="line.matched_payment"
                :to="`/payments/${line.matched_payment.id}`"
                class="underline"
              >
                {{ line.matched_payment.ref_code }}
              </RouterLink>
              <span v-else class="text-slate-400">—</span>
            </td>
          </tr>
          <tr v-if="result && result.items.length === 0">
            <td colspan="7" class="px-4 py-8 text-center text-slate-500">
              {{ matched === 'false' && !search ? 'Every bank line is matched.' : 'No bank lines match.' }}
            </td>
          </tr>
          <tr v-if="!result && loading">
            <td colspan="7" class="px-4 py-8 text-center text-slate-500">Loading…</td>
          </tr>
        </tbody>
      </table>
    </div>

    <PagerBar
      v-if="result"
      v-model="page"
      :total="result.total"
      :page-size="PAGE_SIZE"
      :noun="['line', 'lines']"
    />
  </section>
</template>
