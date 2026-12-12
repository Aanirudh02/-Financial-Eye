<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { listPartyAlerts, OUTCOME_NAMES, type AlertSummary } from '../api/alerts'
import { ApiError } from '../api/client'
import {
  getPartySummary,
  listInvoices,
  listPayments,
  type InvoiceSummary,
  type PartySummary,
  type PaymentSummary,
} from '../api/finance'
import AlertBadges from '../components/AlertBadges.vue'
import InvoiceStatusBadge from '../components/InvoiceStatusBadge.vue'
import PaginationBar from '../components/PaginationBar.vue'
import { day, money } from '../format'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const route = useRoute()

const summary = ref<PartySummary | null>(null)
const openInvoices = ref<InvoiceSummary[]>([])
const openTotal = ref(0)
const payments = ref<PaymentSummary[]>([])
const error = ref<string | null>(null)
const cases = ref<AlertSummary[]>([])
const caseTotal = ref(0)
const casePage = ref(1)
const casePageSize = ref(10)

async function loadCases() {
  try {
    const found = await listPartyAlerts(Number(route.params.id), casePage.value, casePageSize.value)
    cases.value = found.items
    caseTotal.value = found.total
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not load the investigation history'
  }
}
watch([casePage, casePageSize], loadCases)

async function load() {
  casePage.value = 1
  const id = Number(route.params.id)
  error.value = null
  try {
    const [found, invoices, recent] = await Promise.all([
      getPartySummary(id),
      listInvoices({ party_id: id, status: ['unpaid', 'partial'], sort: 'due_date', page_size: 10 }),
      listPayments({ party_id: id, page_size: 5 }),
    ])
    summary.value = found
    openInvoices.value = invoices.items
    openTotal.value = invoices.total
    payments.value = recent.items
    await loadCases()
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not load the party'
  }
}
watch(() => route.params.id, load, { immediate: true })

const isCustomer = computed(() => summary.value?.party.party_type === 'customer')
const invoiceType = computed(() => (isCustomer.value ? 'sales' : 'purchase'))
</script>

<template>
  <section class="space-y-4">
    <RouterLink to="/parties" class="text-sm text-slate-600 underline">
      ← Customers and suppliers
    </RouterLink>
    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <template v-if="summary">
      <div class="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 class="text-lg font-medium">{{ summary.party.name }}</h2>
          <p class="text-sm text-slate-600">
            <span class="font-mono">{{ summary.party.code }}</span> ·
            <span class="capitalize">{{ summary.party.party_type }}</span>
          </p>
        </div>
        <div v-if="auth.canWrite" class="flex gap-2">
          <RouterLink
            :to="{
              name: 'invoice-new',
              query: { type: invoiceType, party_id: summary.party.id },
            }"
            class="rounded border border-slate-300 bg-white px-4 py-2 text-sm font-medium hover:bg-slate-50"
          >
            New invoice
          </RouterLink>
          <RouterLink
            :to="{
              name: 'payment-new',
              query: { direction: isCustomer ? 'in' : 'out', party_id: summary.party.id },
            }"
            class="rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700"
          >
            Record {{ isCustomer ? 'receipt' : 'payment' }}
          </RouterLink>
        </div>
      </div>

      <dl class="grid gap-4 rounded-lg border border-slate-200 bg-white p-6 text-sm sm:grid-cols-4">
        <div>
          <dt class="text-slate-500">{{ isCustomer ? 'Sold' : 'Bought' }} (all time)</dt>
          <dd class="text-base font-medium tabular-nums">{{ money(summary.invoiced_total) }}</dd>
          <dd class="text-slate-500">{{ summary.invoice_count }} invoices</dd>
        </div>
        <div>
          <dt class="text-slate-500">{{ isCustomer ? 'Owed to us' : 'We owe' }}</dt>
          <dd class="text-base font-medium tabular-nums">{{ money(summary.outstanding) }}</dd>
          <dd class="text-slate-500">{{ summary.open_invoice_count }} open invoices</dd>
        </div>
        <div>
          <dt class="text-slate-500">Overdue</dt>
          <dd
            class="text-base font-medium tabular-nums"
            :class="Number(summary.overdue) > 0 ? 'text-red-700' : ''"
          >
            {{ money(summary.overdue) }}
          </dd>
          <dd class="text-slate-500">as of {{ day(summary.as_of) }}</dd>
        </div>
        <div>
          <dt class="text-slate-500">{{ isCustomer ? 'Received' : 'Paid' }} (all time)</dt>
          <dd class="text-base font-medium tabular-nums">{{ money(summary.payments_total) }}</dd>
          <dd class="text-slate-500">
            {{ summary.payment_count }} payments<template v-if="Number(summary.unallocated) > 0">
              · {{ money(summary.unallocated) }} unallocated</template
            >
          </dd>
        </div>
        <div>
          <dt class="text-slate-500">Last invoice</dt>
          <dd>{{ day(summary.last_invoice_date) }}</dd>
        </div>
        <div>
          <dt class="text-slate-500">Last payment</dt>
          <dd>{{ day(summary.last_payment_date) }}</dd>
        </div>
        <div>
          <dt class="text-slate-500">Open flags</dt>
          <dd>{{ summary.open_flags }}</dd>
          <dd class="text-xs text-slate-500">from the latest detection run</dd>
        </div>
      </dl>

      <div class="rounded-lg border border-slate-200 bg-white p-6">
        <div class="flex items-center justify-between">
          <h3 class="font-medium">Open invoices</h3>
          <RouterLink
            :to="{ name: 'invoices', query: { party_id: summary.party.id } }"
            class="text-sm underline"
          >
            All invoices
          </RouterLink>
        </div>
        <p v-if="openInvoices.length === 0" class="mt-2 text-sm text-slate-500">None.</p>
        <table v-else class="mt-3 w-full text-left text-sm">
          <thead class="text-slate-600">
            <tr>
              <th class="py-1 font-medium">Invoice</th>
              <th class="py-1 font-medium">Number</th>
              <th class="py-1 font-medium">Due</th>
              <th class="py-1 text-right font-medium">Balance</th>
              <th class="py-1 pl-4 font-medium">Status</th>
            </tr>
          </thead>
          <tbody class="tabular-nums">
            <tr v-for="invoice in openInvoices" :key="invoice.id">
              <td class="py-1 font-mono">
                <RouterLink :to="`/invoices/${invoice.id}`" class="underline">
                  {{ invoice.ref_code }}
                </RouterLink>
              </td>
              <td class="py-1">{{ invoice.invoice_number }}</td>
              <td class="py-1">{{ day(invoice.due_date) }}</td>
              <td class="py-1 text-right">{{ money(invoice.balance) }}</td>
              <td class="py-1 pl-4">
                <InvoiceStatusBadge :status="invoice.status" :overdue="invoice.is_overdue" />
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="openTotal > openInvoices.length" class="mt-2 text-xs text-slate-500">
          Showing the {{ openInvoices.length }} due soonest of {{ openTotal }}.
        </p>
      </div>

      <div class="rounded-lg border border-slate-200 bg-white p-6">
        <div class="flex items-center justify-between">
          <h3 class="font-medium">Recent payments</h3>
          <RouterLink
            :to="{ name: 'payments', query: { party_id: summary.party.id } }"
            class="text-sm underline"
          >
            All payments
          </RouterLink>
        </div>
        <p v-if="payments.length === 0" class="mt-2 text-sm text-slate-500">None.</p>
        <table v-else class="mt-3 w-full text-left text-sm">
          <thead class="text-slate-600">
            <tr>
              <th class="py-1 font-medium">Payment</th>
              <th class="py-1 font-medium">Date</th>
              <th class="py-1 font-medium">Method</th>
              <th class="py-1 text-right font-medium">Amount</th>
              <th class="py-1 text-right font-medium">Unallocated</th>
            </tr>
          </thead>
          <tbody class="tabular-nums">
            <tr v-for="payment in payments" :key="payment.id">
              <td class="py-1 font-mono">
                <RouterLink :to="`/payments/${payment.id}`" class="underline">
                  {{ payment.ref_code }}
                </RouterLink>
              </td>
              <td class="py-1">{{ day(payment.payment_date) }}</td>
              <td class="py-1 uppercase">{{ payment.method }}</td>
              <td class="py-1 text-right">{{ money(payment.amount) }}</td>
              <td class="py-1 text-right">
                {{ Number(payment.unallocated) > 0 ? money(payment.unallocated) : '—' }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="rounded-lg border border-slate-200 bg-white p-6">
        <h3 class="font-medium">Investigation history</h3>
        <p class="text-sm text-slate-500">
          Every invoice and payment of this party that detection flagged, with how the case ended.
        </p>
        <p v-if="caseTotal === 0" class="mt-2 text-sm text-slate-500">No flagged records.</p>
        <template v-else>
          <table class="mt-3 w-full text-left text-sm">
            <thead class="text-slate-600">
              <tr>
                <th class="py-1 font-medium">Case</th>
                <th class="py-1 font-medium">Record</th>
                <th class="py-1 font-medium">Date</th>
                <th class="py-1 font-medium">Risk</th>
                <th class="py-1 font-medium">Status</th>
                <th class="py-1 font-medium">Outcome</th>
              </tr>
            </thead>
            <tbody class="tabular-nums">
              <tr v-for="item in cases" :key="item.id" class="align-top">
                <td class="py-1">
                  <RouterLink :to="`/investigation/${item.id}`" class="underline">
                    #{{ item.id }}
                  </RouterLink>
                </td>
                <td class="py-1">
                  <span class="font-mono">{{ item.record?.ref_code ?? '—' }}</span>
                  <div class="text-xs text-slate-500">{{ item.reasons[0]?.message }}</div>
                </td>
                <td class="py-1">{{ item.record ? day(item.record.date) : '—' }}</td>
                <td class="py-1"><AlertBadges :level="item.risk_level" :score="item.risk_score" /></td>
                <td class="py-1"><AlertBadges :status="item.status" /></td>
                <td class="py-1">{{ item.outcome ? OUTCOME_NAMES[item.outcome] : '—' }}</td>
              </tr>
            </tbody>
          </table>
          <div class="mt-3">
            <PaginationBar v-model:page="casePage" v-model:page-size="casePageSize" :total="caseTotal" />
          </div>
        </template>
      </div>
    </template>
  </section>
</template>
