<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { caseReport, type CaseReport } from '../api/ai'
import { OUTCOME_NAMES, STATUS_NAMES } from '../api/alerts'
import { ApiError } from '../api/client'
import { SIGNAL_NAMES } from '../api/detection'
import AiText from '../components/AiText.vue'
import { day, money } from '../format'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const route = useRoute()
const id = computed(() => Number(route.params.id))
const report = ref<CaseReport | null>(null)
const error = ref<string | null>(null)
const loading = ref(false)

async function load() {
  loading.value = true
  error.value = null
  try {
    report.value = await caseReport(id.value)
  } catch (e) {
    report.value = null
    error.value = e instanceof ApiError ? e.message : 'Could not make the report'
  } finally {
    loading.value = false
  }
}
watch(id, load, { immediate: true })

const printReport = () => window.print()
const link = (entity: 'invoice' | 'payment', recordId: number) =>
  `/${entity === 'invoice' ? 'invoices' : 'payments'}/${recordId}`
const when = (value: string) =>
  new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(value),
  )
</script>

<template>
  <section class="report space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-3 print:hidden">
      <RouterLink :to="`/investigation/${id}`" class="text-sm text-slate-600 underline">
        ← Back to the case
      </RouterLink>
      <div class="flex gap-2 text-sm">
        <button
          :disabled="loading"
          class="rounded border border-slate-300 px-3 py-1.5 hover:bg-slate-50 disabled:opacity-40"
          @click="load"
        >
          Write again
        </button>
        <button
          :disabled="!report"
          class="rounded bg-slate-900 px-3 py-1.5 text-white hover:bg-slate-700 disabled:opacity-40"
          @click="printReport"
        >
          Print or save as PDF
        </button>
      </div>
    </div>
    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>
    <p v-if="loading" class="text-sm text-slate-500">
      Making the report; the AI part can take up to a minute.
    </p>

    <article v-if="report && !loading" class="space-y-5 rounded-lg border border-slate-200 bg-white p-8 print:border-0 print:p-0">
      <header>
        <p class="text-sm text-slate-500">{{ auth.company?.name }} · Investigation report</p>
        <h2 class="text-xl font-semibold">
          Case {{ report.case.id }}
          <span v-if="report.case.record" class="font-mono">· {{ report.case.record.ref_code }}</span>
        </h2>
        <p class="text-sm text-slate-600">
          Risk {{ report.case.risk_score }} ({{ report.case.risk_level }}) ·
          {{ STATUS_NAMES[report.case.status] }}
          <template v-if="report.case.outcome">: {{ OUTCOME_NAMES[report.case.outcome] }}</template>
          <template v-if="report.case.assignee"> · assigned to {{ report.case.assignee.email }}</template>
          · made on {{ day(report.generated_on) }}
        </p>
      </header>

      <section>
        <h3 class="mb-2 font-medium">Summary</h3>
        <AiText :result="report.narrative" />
      </section>

      <section v-if="report.case.record">
        <h3 class="mb-2 font-medium">Flagged record</h3>
        <table class="w-full text-left text-sm">
          <tbody class="tabular-nums">
            <tr><th class="w-40 py-0.5 font-normal text-slate-500">Record</th>
              <td><RouterLink :to="link(report.case.record.entity_type, report.case.record.id)" class="font-mono underline">{{ report.case.record.ref_code }}</RouterLink> ({{ report.case.record.kind }})</td></tr>
            <tr><th class="py-0.5 font-normal text-slate-500">Party</th>
              <td>{{ report.case.record.party.name }} ({{ report.case.record.party.code }})</td></tr>
            <tr><th class="py-0.5 font-normal text-slate-500">Date</th><td>{{ day(report.case.record.date) }}</td></tr>
            <tr><th class="py-0.5 font-normal text-slate-500">Amount</th><td>{{ money(report.case.record.amount) }}</td></tr>
            <tr><th class="py-0.5 font-normal text-slate-500">Number</th><td>{{ report.case.record.number ?? '—' }}</td></tr>
          </tbody>
        </table>
      </section>

      <section>
        <h3 class="mb-2 font-medium">Signals</h3>
        <table class="w-full text-left text-sm">
          <thead class="text-slate-600">
            <tr><th class="py-1 font-medium">Signal</th><th class="py-1 font-medium">Detail</th><th class="py-1 text-right font-medium">Points</th></tr>
          </thead>
          <tbody>
            <tr v-for="signal in report.case.signals" :key="signal.code" class="align-top">
              <td class="py-1 pr-3">{{ SIGNAL_NAMES[signal.code] ?? signal.code }}</td>
              <td class="py-1 pr-3">{{ signal.message }}</td>
              <td class="py-1 text-right tabular-nums">{{ signal.points }}</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section v-if="report.case.related.length">
        <h3 class="mb-2 font-medium">Related records</h3>
        <table class="w-full text-left text-sm">
          <thead class="text-slate-600">
            <tr><th class="py-1 font-medium">Record</th><th class="py-1 font-medium">Date</th><th class="py-1 font-medium">Number</th><th class="py-1 text-right font-medium">Amount</th></tr>
          </thead>
          <tbody class="tabular-nums">
            <tr v-for="record in report.case.related" :key="record.ref_code">
              <td class="py-1"><RouterLink :to="link(record.entity_type, record.id)" class="font-mono underline">{{ record.ref_code }}</RouterLink></td>
              <td class="py-1">{{ day(record.date) }}</td>
              <td class="py-1">{{ record.number ?? '—' }}</td>
              <td class="py-1 text-right">{{ money(record.amount) }}</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section v-if="report.party">
        <h3 class="mb-2 font-medium">Party as of {{ day(report.party.as_of) }}</h3>
        <dl class="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-3">
          <div><dt class="text-slate-500">Invoiced</dt><dd class="tabular-nums">{{ money(report.party.invoiced_total) }} ({{ report.party.invoice_count }})</dd></div>
          <div><dt class="text-slate-500">Outstanding</dt><dd class="tabular-nums">{{ money(report.party.outstanding) }}</dd></div>
          <div><dt class="text-slate-500">Overdue</dt><dd class="tabular-nums">{{ money(report.party.overdue) }}</dd></div>
          <div><dt class="text-slate-500">Payments</dt><dd class="tabular-nums">{{ money(report.party.payments_total) }} ({{ report.party.payment_count }})</dd></div>
          <div><dt class="text-slate-500">Open flags</dt><dd>{{ report.party.open_flags }}</dd></div>
        </dl>
      </section>

      <section>
        <h3 class="mb-2 font-medium">Notes</h3>
        <p v-if="!report.case.notes.length" class="text-sm text-slate-500">No notes.</p>
        <ul v-else class="space-y-2 text-sm">
          <li v-for="note in report.case.notes" :key="note.id">
            <p class="whitespace-pre-wrap">{{ note.note }}</p>
            <p class="text-xs text-slate-500">{{ note.author }} · {{ when(note.created_at) }}</p>
          </li>
        </ul>
      </section>

      <section>
        <h3 class="mb-2 font-medium">History</h3>
        <p v-if="!report.case.history.length" class="text-sm text-slate-500">Nothing yet.</p>
        <ol v-else class="space-y-1 text-sm">
          <li v-for="event in report.case.history" :key="event.id">
            {{ when(event.at) }} · {{ event.user ?? 'System' }} · {{ event.summary }}
          </li>
        </ol>
      </section>

      <section v-if="report.case.attachments.length">
        <h3 class="mb-2 font-medium">Attachments</h3>
        <ul class="text-sm">
          <li v-for="file in report.case.attachments" :key="file.id">{{ file.file_name }}</li>
        </ul>
      </section>

      <footer class="border-t border-slate-200 pt-3 text-xs text-slate-500">
        Facts and tables come from the records. The summary is
        {{ report.narrative.source === 'ai' ? 'AI text, checked against the records' : 'standard text' }};
        the risk score orders the review queue and is not the chance of fraud.
      </footer>
    </article>
  </section>
</template>

<style>
@media print {
  /* only the report: no navigation, no page background */
  body header,
  body nav {
    display: none !important;
  }
  .report article header {
    display: block !important;
  }
  body,
  body > div,
  main {
    background: white !important;
    max-width: none !important;
    padding: 0 !important;
  }
  .report a {
    color: inherit;
    text-decoration: none;
  }
}
</style>
