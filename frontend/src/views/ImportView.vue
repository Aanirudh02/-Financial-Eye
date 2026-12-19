<script setup lang="ts">
import SkeletonRows from '../components/SkeletonRows.vue'
import EmptyState from '../components/EmptyState.vue'
import AppIcon from '../components/AppIcon.vue'
import { computed, onMounted, ref, watch } from 'vue'
import ErrorNote from '../components/ErrorNote.vue'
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
import PaginationBar from '../components/PaginationBar.vue'
import { when } from '../format'
import { useAuthStore } from '../stores/auth'

const MAX_BYTES = 5 * 1024 * 1024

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
const historySize = ref(10)
const historyError = ref<string | null>(null)

const selected = computed(() => ENTITIES.find((e) => e.value === entity.value)!)

const dragging = ref(false)
function onDrop(event: DragEvent) {
  dragging.value = false
  const dropped = event.dataTransfer?.files[0]
  if (!dropped) return
  if (/\.(csv|xlsx)$/i.test(dropped.name)) return choose(dropped)
  error.value = 'Choose a .csv or .xlsx file.'
}

function onFileChosen(event: Event) {
  choose((event.target as HTMLInputElement).files?.[0] ?? null)
}

function choose(chosen: File | null) {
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
    if (historyPage.value === 1) await loadHistory()
    else historyPage.value = 1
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
    history.value = await listImports(historyPage.value, historySize.value)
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

watch(historyPage, loadHistory)
watch(historySize, () => {
  if (historyPage.value === 1) return loadHistory()
  historyPage.value = 1 // the watcher above loads it
})

const labelOf = (value: ImportEntity) => ENTITIES.find((e) => e.value === value)?.label ?? value

onMounted(loadHistory)
</script>

<template>
  <section class="space-y-5">
    <div>
      <h1 class="page-title">Import data</h1>
      <p class="page-note">
        Import in this order: customers and suppliers, invoices, payments, then bank transactions.
      </p>
    </div>

    <form
      v-if="auth.canWrite"
      class="card space-y-5 p-6"
      @submit.prevent="upload"
    >
      <fieldset>
        <legend class="card-title">1. What are you importing?</legend>
        <div class="mt-3 grid gap-3 sm:grid-cols-2">
          <label
            v-for="option in ENTITIES"
            :key="option.value"
            class="flex cursor-pointer gap-3 rounded-xl border p-4 transition-colors"
            :class="
              entity === option.value
                ? 'border-brand bg-brand-soft'
                : 'border-line hover:border-line-strong hover:bg-subtle'
            "
          >
            <input v-model="entity" type="radio" name="entity" :value="option.value" class="mt-1" />
            <span>
              <span class="block font-medium">{{ option.label }}</span>
              <span class="block text-muted">{{ option.hint }}</span>
            </span>
          </label>
        </div>
      </fieldset>

      <div>
        <p class="card-title">2. Use the template's columns</p>
        <p class="mt-1 text-muted">
          Download an empty {{ selected.label.toLowerCase() }} template:
          <button type="button" class="link" @click="template('csv')">
            CSV
          </button>
          or
          <button type="button" class="link" @click="template('xlsx')">
            Excel</button
          >. Dates can be YYYY-MM-DD or DD/MM/YYYY.
        </p>
      </div>

      <div>
        <p class="card-title">3. Choose the file</p>
        <label
          class="mt-3 flex cursor-pointer flex-col items-center gap-1 rounded-xl border border-dashed px-4 py-8 text-center transition-colors focus-within:border-brand"
          :class="dragging ? 'border-brand bg-brand-soft' : 'border-line-strong hover:bg-subtle'"
          @dragover.prevent="dragging = true"
          @dragleave="dragging = false"
          @drop.prevent="onDrop"
        >
          <AppIcon :name="file ? 'file' : 'upload'" :size="24" class="text-link" />
          <span v-if="file" class="font-medium">{{ file.name }}</span>
          <span v-else class="font-medium">Drop a file here, or <span class="text-link">browse</span></span>
          <span class="text-xs text-muted">.csv or .xlsx, up to 5 MB and 20,000 rows</span>
          <input
            ref="fileInput"
            type="file"
            accept=".csv,.xlsx"
            aria-label="Choose the file"
            class="sr-only"
            @change="onFileChosen"
          />
        </label>
      </div>

      <label class="flex items-start gap-2">
        <input v-model="skipInvalid" type="checkbox" class="mt-1" />
        <span>
          Import the valid rows even if some rows have errors
          <span class="block text-muted">
            Normally nothing is imported until every row is valid, so you can fix the file and
            upload it again.
          </span>
        </span>
      </label>

      <ErrorNote v-if="error" :text="error" />

      <button
        type="submit"
        :disabled="!file || uploading"
        class="btn btn-primary"
      >
        {{ uploading ? 'Importing…' : `Import ${selected.label.toLowerCase()}` }}
      </button>
    </form>

    <p v-else class="card p-6 text-muted">
      Your account is read-only, so you cannot import files. You can see past imports below.
    </p>

    <ErrorNote v-if="error && !auth.canWrite" :text="error" />

    <ImportResultPanel v-if="result" :result="result" />

    <ErrorNote v-if="historyError" :text="historyError" />
    <div class="card">
      <h2 class="card-title p-5 pb-3">Recent imports</h2>
      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>When</th>
              <th>Type</th>
              <th>File</th>
              <th>Result</th>
              <th class="num">Rows imported</th>
              <th><span class="sr-only">Details</span></th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="item in history?.items ?? []"
              :key="item.id"
            >
              <td class="whitespace-nowrap">{{ when(item.created_at) }}</td>
              <td>{{ labelOf(item.entity_type) }}</td>
              <td>{{ item.file_name }}</td>
              <td><StatusBadge :status="item.status" /></td>
              <td class="num">{{ item.rows_imported }} / {{ item.rows_total }}</td>
              <td class="num">
                <button class="link" @click="showImport(item.id)">
                  Details
                </button>
              </td>
            </tr>
            <SkeletonRows v-if="!history && !historyError" :columns="6" :rows="3" />
          </tbody>
        </table>
      </div>
      <EmptyState
        v-if="history && history.total === 0"
        icon="upload"
        title="No imports yet"
        text="Files you import are listed here with their result."
      />
      <PaginationBar
        v-else-if="history"
        v-model:page="historyPage"
        v-model:page-size="historySize"
        :total="history.total"
      />
    </div>
  </section>
</template>
