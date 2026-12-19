<script setup lang="ts">
import { computed } from 'vue'
import { ENTITIES, type ImportResult } from '../api/imports'
import StatusBadge from './ImportStatusBadge.vue'

const props = defineProps<{ result: ImportResult }>()

const entityLabel = computed(
  () => ENTITIES.find((e) => e.value === props.result.entity_type)?.label ?? props.result.entity_type,
)

const summary = computed(() => {
  const r = props.result
  if (r.status === 'completed') return `All ${r.rows_imported} rows were imported.`
  if (r.status === 'completed_with_errors')
    return `${r.rows_imported} of ${r.rows_total} rows were imported. The rows below were skipped.`
  if (r.rows_total === 0) return 'The file could not be read. Nothing was imported.'
  return 'Nothing was imported. Fix the rows below and upload the whole file again.'
})
</script>

<template>
  <section class="card p-6" aria-live="polite">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h2 class="card-title">
        {{ entityLabel }}: <span class="font-normal text-muted">{{ result.file_name }}</span>
      </h2>
      <StatusBadge :status="result.status" />
    </div>
    <p class="mt-2">{{ summary }}</p>

    <dl class="facts mt-4 grid grid-cols-3 gap-4 sm:max-w-md">
      <div>
        <dt class="text-muted">Rows in file</dt>
        <dd class="text-lg font-semibold">{{ result.rows_total }}</dd>
      </div>
      <div>
        <dt class="text-muted">Imported</dt>
        <dd class="text-lg font-semibold">{{ result.rows_imported }}</dd>
      </div>
      <div>
        <dt class="text-muted">Not imported</dt>
        <dd class="text-lg font-semibold" :class="result.rows_failed ? 'text-danger-text' : ''">
          {{ result.rows_failed }}
        </dd>
      </div>
    </dl>

    <p
      v-if="result.status === 'completed_with_errors'"
      class="notice notice-warn mt-4"
    >
      To add the skipped rows, upload a file containing only those rows, corrected. Uploading the
      whole file again would import the other rows a second time.
    </p>

    <div v-if="result.errors.length" class="mt-4 max-h-96 overflow-auto rounded-xl border border-line">
      <table class="table">
        <thead class="sticky top-0 bg-surface">
          <tr>
            <th>Row</th>
            <th>Column</th>
            <th>Problem</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="(error, index) in result.errors"
            :key="index"
          >
            <td class="ref">{{ error.row ?? '—' }}</td>
            <td class="ref">{{ error.column ?? '—' }}</td>
            <td>{{ error.message }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="result.errors.length" class="mt-2 text-xs text-muted">
      Row numbers are as shown in Excel: the header is row 1.
    </p>
  </section>
</template>
