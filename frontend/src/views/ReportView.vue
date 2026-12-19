<script setup lang="ts">
import PageSkeleton from '../components/PageSkeleton.vue'
import AppIcon from '../components/AppIcon.vue'
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { caseReport, type CaseReport } from '../api/ai'
import { OUTCOME_NAMES, STATUS_NAMES } from '../api/alerts'
import ErrorNote from '../components/ErrorNote.vue'
import { ApiError } from '../api/client'
import { LEARNED_CODE, SIGNAL_NAMES } from '../api/detection'
import AiText from '../components/AiText.vue'
import { day, money, when } from '../format'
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
</script>

<template>
  <section class="report mx-auto max-w-4xl space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-3 print:hidden">
      <RouterLink :to="`/investigation/${id}`" class="back-link">
        <AppIcon name="back" :size="16" /> Back to the case
      </RouterLink>
      <div class="flex gap-2">
        <button
          :disabled="loading"
          class="btn btn-secondary"
          @click="load"
        >
          Write again
        </button>
        <button
          :disabled="!report"
          class="btn btn-primary"
          @click="printReport"
        >
          <AppIcon name="print" :size="16" /> Print or save as PDF
        </button>
      </div>
    </div>
    <ErrorNote v-if="error" :text="error" />
    <div v-if="loading" class="space-y-4">
      <p role="status" class="text-muted">Making the report; the AI part can take up to a minute.</p>
      <PageSkeleton />
    </div>

    <article v-if="report && !loading" class="card space-y-7 p-6 sm:p-10">
      <header class="border-b border-line pb-5">
        <p class="text-muted">{{ auth.company?.name }} · Investigation report</p>
        <h1 class="page-title my-1">
          Case {{ report.case.id }}
          <span v-if="report.case.record" class="font-mono text-xl font-medium text-muted">{{ report.case.record.ref_code }}</span>
        </h1>
        <p class="text-muted">
          Risk {{ report.case.risk_score }} ({{ report.case.risk_level }}) ·
          {{ STATUS_NAMES[report.case.status] }}
          <template v-if="report.case.outcome">: {{ OUTCOME_NAMES[report.case.outcome] }}</template>
          <template v-if="report.case.assignee"> · assigned to {{ report.case.assignee.email }}</template>
          · made on {{ day(report.generated_on) }}
        </p>
      </header>

      <section>
        <h2 class="card-title mb-2">Summary</h2>
        <AiText :result="report.narrative" />
      </section>

      <section v-if="report.case.record">
        <h2 class="card-title mb-2">Flagged record</h2>
        <table class="table table-compact table-flush">
          <tbody>
            <tr><th class="w-40">Record</th>
              <td><RouterLink :to="link(report.case.record.entity_type, report.case.record.id)" class="link ref">{{ report.case.record.ref_code }}</RouterLink> ({{ report.case.record.kind }})</td></tr>
            <tr><th class="font-normal text-muted">Party</th>
              <td>{{ report.case.record.party.name }} ({{ report.case.record.party.code }})</td></tr>
            <tr><th class="font-normal text-muted">Date</th><td>{{ day(report.case.record.date) }}</td></tr>
            <tr><th class="font-normal text-muted">Amount</th><td>{{ money(report.case.record.amount) }}</td></tr>
            <tr><th class="font-normal text-muted">Number</th><td>{{ report.case.record.number ?? '—' }}</td></tr>
          </tbody>
        </table>
      </section>

      <section>
        <h2 class="card-title mb-2">Signals</h2>
        <table class="table table-compact table-flush">
          <thead>
            <tr><th>Signal</th><th>Detail</th><th class="num">Points</th></tr>
          </thead>
          <tbody>
            <tr v-for="signal in report.case.signals" :key="signal.code" class="align-top">
              <td>
                {{ signal.code === LEARNED_CODE ? 'Learned model' : (SIGNAL_NAMES[signal.code] ?? signal.code) }}
              </td>
              <td>{{ signal.message }}</td>
              <td class="num">{{ signal.code === LEARNED_CODE ? '—' : signal.points }}</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section v-if="report.case.related.length">
        <h2 class="card-title mb-2">Related records</h2>
        <table class="table table-compact table-flush">
          <thead>
            <tr><th>Record</th><th>Date</th><th>Number</th><th class="num">Amount</th></tr>
          </thead>
          <tbody>
            <tr v-for="record in report.case.related" :key="record.ref_code">
              <td><RouterLink :to="link(record.entity_type, record.id)" class="link ref">{{ record.ref_code }}</RouterLink></td>
              <td>{{ day(record.date) }}</td>
              <td>{{ record.number ?? '—' }}</td>
              <td class="num">{{ money(record.amount) }}</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section v-if="report.party">
        <h2 class="card-title mb-2">Party as of {{ day(report.party.as_of) }}</h2>
        <dl class="facts grid gap-x-6 gap-y-1 sm:grid-cols-3">
          <div><dt class="text-muted">Invoiced</dt><dd class="tabular-nums">{{ money(report.party.invoiced_total) }} ({{ report.party.invoice_count }})</dd></div>
          <div><dt class="text-muted">Outstanding</dt><dd class="tabular-nums">{{ money(report.party.outstanding) }}</dd></div>
          <div><dt class="text-muted">Overdue</dt><dd class="tabular-nums">{{ money(report.party.overdue) }}</dd></div>
          <div><dt class="text-muted">Payments</dt><dd class="tabular-nums">{{ money(report.party.payments_total) }} ({{ report.party.payment_count }})</dd></div>
          <div><dt class="text-muted">Open flags</dt><dd>{{ report.party.open_flags }}</dd></div>
        </dl>
      </section>

      <section>
        <h2 class="card-title mb-2">Notes</h2>
        <p v-if="!report.case.notes.length" class="text-muted">No notes.</p>
        <ul v-else class="space-y-2">
          <li v-for="note in report.case.notes" :key="note.id">
            <p class="whitespace-pre-wrap">{{ note.note }}</p>
            <p class="text-xs text-muted">{{ note.author }} · {{ when(note.created_at) }}</p>
          </li>
        </ul>
      </section>

      <section>
        <h2 class="card-title mb-2">History</h2>
        <p v-if="!report.case.history.length" class="text-muted">Nothing yet.</p>
        <ol v-else class="space-y-1">
          <li v-for="event in report.case.history" :key="event.id">
            {{ when(event.at) }} · {{ event.user ?? 'System' }} · {{ event.summary }}
          </li>
        </ol>
      </section>

      <section v-if="report.case.attachments.length">
        <h2 class="card-title mb-2">Attachments</h2>
        <ul class="text-sm">
          <li v-for="file in report.case.attachments" :key="file.id">{{ file.file_name }}</li>
        </ul>
      </section>

      <footer class="border-t border-line pt-4 text-xs text-muted">
        Facts and tables come from the records. The summary is
        {{ report.narrative.source === 'ai' ? 'AI text, checked against the records' : 'standard text' }};
        the risk score orders the review queue and is not the chance of fraud.
      </footer>
    </article>
  </section>
</template>
