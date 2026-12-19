<script setup lang="ts">
import AppIcon from '../components/AppIcon.vue'
import PartyForm from '../components/PartyForm.vue'
import PartyProfileCard from '../components/PartyProfileCard.vue'
import AppDialog from '../components/AppDialog.vue'
import PageSkeleton from '../components/PageSkeleton.vue'
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { listPartyAlerts, OUTCOME_NAMES, type AlertSummary } from '../api/alerts'
import ErrorNote from '../components/ErrorNote.vue'
import { ApiError } from '../api/client'
import {
  getPartySummary,
  listInvoices,
  listPayments,
  type InvoiceSummary,
  type PartySummary,
  type PaymentSummary,
  METHOD_NAMES,
} from '../api/finance'
import AlertBadges from '../components/AlertBadges.vue'
import InvoiceStatusBadge from '../components/InvoiceStatusBadge.vue'
import PaginationBar from '../components/PaginationBar.vue'
import { day, money } from '../format'
import { useAuthStore } from '../stores/auth'
import { getParty, getPartyProfile, type Party, type PartyProfile } from '../api/parties'
import { toast } from '../ui/feedback'
import { confirmDeleteParty } from '../ui/parties'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const summary = ref<PartySummary | null>(null)
const profile = ref<PartyProfile | null>(null)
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
watch(casePage, loadCases)
watch(casePageSize, () => {
  if (casePage.value === 1) return loadCases()
  casePage.value = 1 // the watcher above loads it
})

async function load() {
  casePage.value = 1
  const id = Number(route.params.id)
  error.value = null
  try {
    const [found, invoices, recent, described] = await Promise.all([
      getPartySummary(id),
      listInvoices({ party_id: id, status: ['unpaid', 'partial'], sort: 'due_date', page_size: 10 }),
      listPayments({ party_id: id, page_size: 5 }),
      getPartyProfile(id),
    ])
    summary.value = found
    profile.value = described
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

// the summary has no contact details, so the form asks for the whole party first
const editing = ref<Party | null>(null)
async function edit() {
  error.value = null
  try {
    editing.value = await getParty(Number(route.params.id))
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not load the party'
  }
}
async function edited(party: Party) {
  editing.value = null
  toast(`${party.name} is saved.`)
  await load()
}
</script>

<template>
  <section class="space-y-5">
    <RouterLink to="/parties" class="back-link"><AppIcon name="back" :size="16" /> Customers and suppliers</RouterLink>
    <ErrorNote v-if="error" :text="error" />

    <template v-if="summary">
      <div class="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 class="page-title">{{ summary.party.name }}</h1>
          <p class="text-muted">
            <span class="font-mono">{{ summary.party.code }}</span> ·
            <span class="capitalize">{{ summary.party.party_type }}</span>
            <span v-if="profile?.is_related_party" class="badge badge-violet ml-2">Related party</span>
          </p>
        </div>
        <div v-if="auth.canWrite" class="flex flex-wrap gap-2">
          <button
            v-if="summary.invoice_count === 0 && summary.payment_count === 0"
            class="btn btn-danger-quiet"
            @click="confirmDeleteParty(summary.party, () => router.push('/parties'))"
          >
            <AppIcon name="trash" :size="16" /> Delete
          </button>
          <button class="btn btn-secondary" @click="edit">
            <AppIcon name="edit" :size="16" /> Edit
          </button>
          <RouterLink
            :to="{
              name: 'invoice-new',
              query: { type: invoiceType, party_id: summary.party.id },
            }"
            class="btn btn-secondary"
          >
            New invoice
          </RouterLink>
          <RouterLink
            :to="{
              name: 'payment-new',
              query: { direction: isCustomer ? 'in' : 'out', party_id: summary.party.id },
            }"
            class="btn btn-primary"
          >
            Record {{ isCustomer ? 'receipt' : 'payment' }}
          </RouterLink>
        </div>
      </div>

      <dl class="facts card grid grid-cols-2 gap-5 p-5 sm:grid-cols-4">
        <div>
          <dt class="text-muted">{{ isCustomer ? 'Sold' : 'Bought' }} (all time)</dt>
          <dd class="text-lg font-semibold tabular-nums">{{ money(summary.invoiced_total) }}</dd>
          <dd class="text-muted">{{ summary.invoice_count }} invoices</dd>
        </div>
        <div>
          <dt class="text-muted">{{ isCustomer ? 'Owed to us' : 'We owe' }}</dt>
          <dd class="text-lg font-semibold tabular-nums">{{ money(summary.outstanding) }}</dd>
          <dd class="text-muted">{{ summary.open_invoice_count }} open invoices</dd>
        </div>
        <div>
          <dt class="text-muted">Overdue</dt>
          <dd
            class="text-lg font-semibold tabular-nums"
            :class="Number(summary.overdue) > 0 ? 'text-danger-text' : ''"
          >
            {{ money(summary.overdue) }}
          </dd>
          <dd class="text-muted">as of {{ day(summary.as_of) }}</dd>
        </div>
        <div>
          <dt class="text-muted">{{ isCustomer ? 'Received' : 'Paid' }} (all time)</dt>
          <dd class="text-lg font-semibold tabular-nums">{{ money(summary.payments_total) }}</dd>
          <dd class="text-muted">
            {{ summary.payment_count }} payments<template v-if="Number(summary.unallocated) > 0">
              · {{ money(summary.unallocated) }} unallocated</template
            >
          </dd>
        </div>
        <div>
          <dt class="text-muted">Last invoice</dt>
          <dd>{{ day(summary.last_invoice_date) }}</dd>
        </div>
        <div>
          <dt class="text-muted">Last payment</dt>
          <dd>{{ day(summary.last_payment_date) }}</dd>
        </div>
        <div>
          <dt class="text-muted">Open flags</dt>
          <dd>{{ summary.open_flags }}</dd>
          <dd class="text-xs text-muted">from the latest detection run</dd>
        </div>
      </dl>

      <PartyProfileCard v-if="profile" :profile="profile" />

      <div class="card p-5">
        <div class="flex items-center justify-between">
          <h2 class="card-title">Open invoices</h2>
          <RouterLink
            :to="{ name: 'invoices', query: { party_id: summary.party.id } }"
            class="link"
          >
            All invoices
          </RouterLink>
        </div>
        <p v-if="openInvoices.length === 0" class="mt-2 text-muted">Nothing is waiting to be paid.</p>
        <div v-else class="table-wrap mt-3"><table class="table table-flush">
          <thead>
            <tr>
              <th>Invoice</th>
              <th>Number</th>
              <th>Due</th>
              <th class="num">Balance</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="invoice in openInvoices" :key="invoice.id">
              <td>
                <RouterLink :to="`/invoices/${invoice.id}`" class="link ref">
                  {{ invoice.ref_code }}
                </RouterLink>
              </td>
              <td>{{ invoice.invoice_number }}</td>
              <td>{{ day(invoice.due_date) }}</td>
              <td class="num">{{ money(invoice.balance) }}</td>
              <td>
                <InvoiceStatusBadge :status="invoice.status" :overdue="invoice.is_overdue" />
              </td>
            </tr>
          </tbody>
        </table></div>
        <p v-if="openTotal > openInvoices.length" class="mt-2 text-xs text-muted">
          Showing the {{ openInvoices.length }} due soonest of {{ openTotal }}.
        </p>
      </div>

      <div class="card p-5">
        <div class="flex items-center justify-between">
          <h2 class="card-title">Recent payments</h2>
          <RouterLink
            :to="{ name: 'payments', query: { party_id: summary.party.id } }"
            class="link"
          >
            All payments
          </RouterLink>
        </div>
        <p v-if="payments.length === 0" class="mt-2 text-muted">No payments yet.</p>
        <div v-else class="table-wrap mt-3"><table class="table table-flush">
          <thead>
            <tr>
              <th>Payment</th>
              <th>Date</th>
              <th>Method</th>
              <th class="num">Amount</th>
              <th class="num">Unallocated</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="payment in payments" :key="payment.id">
              <td>
                <RouterLink :to="`/payments/${payment.id}`" class="link ref">
                  {{ payment.ref_code }}
                </RouterLink>
              </td>
              <td>{{ day(payment.payment_date) }}</td>
              <td>{{ METHOD_NAMES[payment.method] }}</td>
              <td class="num">{{ money(payment.amount) }}</td>
              <td class="num">
                {{ Number(payment.unallocated) > 0 ? money(payment.unallocated) : '—' }}
              </td>
            </tr>
          </tbody>
        </table></div>
      </div>

      <div class="card p-5">
        <h2 class="card-title">Investigation history</h2>
        <p class="text-muted">
          Every invoice and payment of this party that detection flagged, with how the case ended.
        </p>
        <p v-if="caseTotal === 0" class="mt-2 text-muted">No flagged records.</p>
        <template v-else>
          <div class="table-wrap mt-3"><table class="table table-flush">
            <thead>
              <tr>
                <th>Case</th>
                <th>Record</th>
                <th>Date</th>
                <th>Risk</th>
                <th>Status</th>
                <th>Outcome</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in cases" :key="item.id" class="align-top">
                <td>
                  <RouterLink :to="`/investigation/${item.id}`" class="link">
                    #{{ item.id }}
                  </RouterLink>
                </td>
                <td>
                  <span class="ref">{{ item.record?.ref_code ?? '—' }}</span>
                  <div class="text-xs text-muted">{{ item.reasons[0]?.message }}</div>
                </td>
                <td>{{ item.record ? day(item.record.date) : '—' }}</td>
                <td><AlertBadges :level="item.risk_level" :score="item.risk_score" /></td>
                <td><AlertBadges :status="item.status" /></td>
                <td>{{ item.outcome ? OUTCOME_NAMES[item.outcome] : '—' }}</td>
              </tr>
            </tbody>
          </table></div>
          <PaginationBar
            v-model:page="casePage"
            v-model:page-size="casePageSize"
            class="-mx-5 -mb-5 mt-1"
            :total="caseTotal"
          />
        </template>
      </div>
    </template>
    <PageSkeleton v-else-if="!error" />

    <AppDialog v-if="editing" :title="`Edit ${editing.name}`" @close="editing = null">
      <PartyForm :party="editing" @saved="edited" @cancel="editing = null" />
    </AppDialog>
  </section>
</template>
