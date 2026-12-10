<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ApiError, type Page } from '../api/client'
import {
  downloadTemplate,
  ENTITIES,
  getImport,
  listImports,
  uploadImport,
  type ImportEntity,
  type ImportResult,
  type ImportSummary,
} from '../api/imports'
import ImportResultPanel from '../components/ImportResultPanel.vue'
import StatusBadge from '../components/ImportStatusBadge.vue'
import { useAuthStore } from '../stores/auth'

const MAX_BYTES = 5 * 1024 * 1024
const HISTORY_SIZE = 10

const auth = useAuthStore()

const entity = ref<ImportEntity>('parties')
const file = ref<File | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
const skipInvalid = ref(false)
const uploading = ref(false)
const error = ref<string | null>(null)
const result = ref<ImportResult | null>(null)

const history = ref<Page<ImportSummary> | null>(null)
const historyPage = ref(1)
const historyError = ref<string | null>(null)

const selected = computed(() => ENTITIES.find((e) => e.value === entity.value)!)
const historyPages = computed(() =>
  history.value ? Math.max(1, Math.ceil(history.value.total / HISTORY_SIZE)) : 1,
)

function onFileChosen(event: Event) {
  const chosen = (event.target as HTMLInputElement).files?.[0] ?? null
  error.value = null
  if (chosen && chosen.size > MAX_BYTES) {
    error.value = 'The file is larger than 5 MB. Split it into smaller files.'
    file.value = null
    return
  }
  file.value = chosen
}

async function upload() {
  if (!file.value) return
  uploading.value = true
  error.value = null
  result.value = null
  try {
    result.value = await uploadImport(entity.value, file.value, skipInvalid.value)
    file.value = null
    if (fileInput.value) fileInput.value.value = ''
    historyPage.value = 1
    await loadHistory()
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Upload failed'
  } finally {
    uploading.value = false
  }
}

async function template(format: 'csv' | 'xlsx') {
  error.value = null
  try {
    await downloadTemplate(entity.value, format)
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Download failed'
  }
}

async function loadHistory() {
  historyError.value = null
  try {
    history.value = await listImports(historyPage.value, HISTORY_SIZE)
  } catch (e) {
    historyError.value = e instanceof ApiError ? e.message : 'Could not load import history'
  }
}

async function showImport(id: number) {
  error.value = null
  try {
    result.value = await getImport(id)
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not load that import'
  }
}

async function changeHistoryPage(delta: number) {
  historyPage.value += delta
  await loadHistory()
}

const labelOf = (value: ImportEntity) => ENTITIES.find((e) => e.value === value)?.label ?? value
const when = (iso: string) =>
  new Date(iso).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })

onMounted(loadHistory)
</script>

<template>
  <section class="space-y-6">
    <div>
      <h2 class="text-lg font-medium">Import data</h2>
      <p class="mt-1 text-sm text-slate-600">
        Import in this order: customers and suppliers, invoices, payments, then bank transactions.
      </p>
    </div>

    <form
      v-if="auth.canWrite"
      class="space-y-5 rounded-lg border border-slate-200 bg-white p-6"
      @submit.prevent="upload"
    >
      <fieldset>
        <legend class="text-sm font-medium text-slate-700">1. What are you importing?</legend>
        <div class="mt-2 grid gap-2 sm:grid-cols-2">
          <label
            v-for="option in ENTITIES"
            :key="option.value"
            class="flex cursor-pointer gap-3 rounded border p-3 text-sm"
            :class="
              entity === option.value
                ? 'border-slate-900 bg-slate-50'
                : 'border-slate-200 hover:border-slate-400'
            "
          >
            <input v-model="entity" type="radio" name="entity" :value="option.value" class="mt-1" />
            <span>
              <span class="block font-medium">{{ option.label }}</span>
              <span class="block text-slate-600">{{ option.hint }}</span>
            </span>
          </label>
        </div>
      </fieldset>

      <div class="text-sm">
        <p class="font-medium text-slate-700">2. Use the template's columns</p>
        <p class="mt-1 text-slate-600">
          Download an empty {{ selected.label.toLowerCase() }} template:
          <button type="button" class="underline hover:text-slate-900" @click="template('csv')">
            CSV
          </button>
          or
          <button type="button" class="underline hover:text-slate-900" @click="template('xlsx')">
            Excel</button
          >. Dates can be YYYY-MM-DD or DD/MM/YYYY.
        </p>
      </div>

      <div class="text-sm">
        <label for="import-file" class="font-medium text-slate-700">3. Choose the file</label>
        <input
          id="import-file"
          ref="fileInput"
          type="file"
          accept=".csv,.xlsx"
          class="mt-2 block w-full text-sm file:mr-3 file:rounded file:border file:border-slate-300 file:bg-white file:px-3 file:py-1.5 file:text-sm hover:file:bg-slate-50"
          @change="onFileChosen"
        />
        <p class="mt-1 text-xs text-slate-500">.csv or .xlsx, up to 5 MB and 20,000 rows.</p>
      </div>

      <label class="flex items-start gap-2 text-sm">
        <input v-model="skipInvalid" type="checkbox" class="mt-1" />
        <span>
          Import the valid rows even if some rows have errors
          <span class="block text-slate-500">
            Normally nothing is imported until every row is valid, so you can fix the file and
            upload it again.
          </span>
        </span>
      </label>

      <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

      <button
        type="submit"
        :disabled="!file || uploading"
        class="rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
      >
        {{ uploading ? 'Importing…' : `Import ${selected.label.toLowerCase()}` }}
      </button>
    </form>

    <p v-else class="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-600">
      Your account is read-only, so you cannot import files. You can see past imports below.
    </p>

    <p v-if="error && !auth.canWrite" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <ImportResultPanel v-if="result" :result="result" />

    <section class="space-y-3">
      <h3 class="font-medium">Recent imports</h3>
      <p v-if="historyError" role="alert" class="text-sm text-red-700">{{ historyError }}</p>
      <div class="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table class="w-full text-left text-sm">
          <thead class="border-b border-slate-200 bg-slate-50 text-slate-600">
            <tr>
              <th class="px-4 py-2 font-medium">When</th>
              <th class="px-4 py-2 font-medium">Type</th>
              <th class="px-4 py-2 font-medium">File</th>
              <th class="px-4 py-2 font-medium">Result</th>
              <th class="px-4 py-2 text-right font-medium">Rows imported</th>
              <th class="px-4 py-2"><span class="sr-only">Details</span></th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="item in history?.items ?? []"
              :key="item.id"
              class="border-b border-slate-100 last:border-0"
            >
              <td class="whitespace-nowrap px-4 py-2">{{ when(item.created_at) }}</td>
              <td class="px-4 py-2">{{ labelOf(item.entity_type) }}</td>
              <td class="px-4 py-2">{{ item.file_name }}</td>
              <td class="px-4 py-2"><StatusBadge :status="item.status" /></td>
              <td class="px-4 py-2 text-right">{{ item.rows_imported }} / {{ item.rows_total }}</td>
              <td class="px-4 py-2 text-right">
                <button class="underline hover:text-slate-900" @click="showImport(item.id)">
                  Details
                </button>
              </td>
            </tr>
            <tr v-if="history && history.items.length === 0">
              <td colspan="6" class="px-4 py-8 text-center text-slate-500">No imports yet.</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="history && historyPages > 1" class="flex items-center justify-end gap-2 text-sm">
        <button
          :disabled="historyPage <= 1"
          class="rounded border border-slate-300 px-3 py-1 disabled:opacity-40"
          @click="changeHistoryPage(-1)"
        >
          Previous
        </button>
        <span>Page {{ historyPage }} of {{ historyPages }}</span>
        <button
          :disabled="historyPage >= historyPages"
          class="rounded border border-slate-300 px-3 py-1 disabled:opacity-40"
          @click="changeHistoryPage(1)"
        >
          Next
        </button>
      </div>
    </section>
  </section>
</template>
