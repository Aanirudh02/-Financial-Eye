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
  <section class="rounded-lg border border-slate-200 bg-white p-6" aria-live="polite">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="font-medium">
        {{ entityLabel }}: <span class="font-normal text-slate-600">{{ result.file_name }}</span>
      </h3>
      <StatusBadge :status="result.status" />
    </div>
    <p class="mt-2 text-sm">{{ summary }}</p>

    <dl class="mt-4 grid grid-cols-3 gap-4 text-sm sm:max-w-md">
      <div>
        <dt class="text-slate-500">Rows in file</dt>
        <dd class="text-lg font-medium">{{ result.rows_total }}</dd>
      </div>
      <div>
        <dt class="text-slate-500">Imported</dt>
        <dd class="text-lg font-medium text-green-700">{{ result.rows_imported }}</dd>
      </div>
      <div>
        <dt class="text-slate-500">Not imported</dt>
        <dd class="text-lg font-medium" :class="result.rows_failed ? 'text-red-700' : ''">
          {{ result.rows_failed }}
        </dd>
      </div>
    </dl>

    <p
      v-if="result.status === 'completed_with_errors'"
      class="mt-4 rounded bg-amber-50 p-3 text-sm text-amber-900"
    >
      To add the skipped rows, upload a file containing only those rows, corrected. Uploading the
      whole file again would import the other rows a second time.
    </p>

    <div v-if="result.errors.length" class="mt-4 max-h-96 overflow-auto rounded border border-slate-200">
      <table class="w-full text-left text-sm">
        <thead class="sticky top-0 bg-slate-50 text-slate-600">
          <tr>
            <th class="px-3 py-2 font-medium">Row</th>
            <th class="px-3 py-2 font-medium">Column</th>
            <th class="px-3 py-2 font-medium">Problem</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="(error, index) in result.errors"
            :key="index"
            class="border-t border-slate-100"
          >
            <td class="px-3 py-1.5 font-mono">{{ error.row ?? '—' }}</td>
            <td class="px-3 py-1.5 font-mono">{{ error.column ?? '—' }}</td>
            <td class="px-3 py-1.5">{{ error.message }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="result.errors.length" class="mt-2 text-xs text-slate-500">
      Row numbers are as shown in Excel: the header is row 1.
    </p>
  </section>
</template>
