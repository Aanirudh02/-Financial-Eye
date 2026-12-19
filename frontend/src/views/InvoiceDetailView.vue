<script setup lang="ts">
import AppIcon from '../components/AppIcon.vue'
import InvoiceEditDialog from '../components/InvoiceEditDialog.vue'
import PageSkeleton from '../components/PageSkeleton.vue'
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import ErrorNote from '../components/ErrorNote.vue'
import { ApiError } from '../api/client'
import { getInvoice, type DuplicateWarning, type Invoice, type InvoiceSaved, METHOD_NAMES } from '../api/finance'
import DuplicateWarnings from '../components/DuplicateWarnings.vue'
import InvoiceStatusBadge from '../components/InvoiceStatusBadge.vue'
import { day, money } from '../format'
import { useAuthStore } from '../stores/auth'
import { toast } from '../ui/feedback'
import { canCancel, confirmCancel, takeWarnings } from '../ui/invoices'

const auth = useAuthStore()
const route = useRoute()

const invoice = ref<Invoice | null>(null)
const error = ref<string | null>(null)
const warnings = ref<DuplicateWarning[]>([])

async function load() {
  error.value = null
  warnings.value = takeWarnings()
  try {
    invoice.value = await getInvoice(Number(route.params.id))
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not load the invoice'
  }
}
watch(() => route.params.id, load, { immediate: true })

const isSales = computed(() => invoice.value?.invoice_type === 'sales')
const canPay = computed(
  () => auth.canWrite && invoice.value && ['unpaid', 'partial'].includes(invoice.value.status),
)
const canEdit = computed(() => auth.canWrite && invoice.value?.status !== 'cancelled')

const editing = ref(false)
function edited(saved: InvoiceSaved) {
  editing.value = false
  invoice.value = saved.invoice
  warnings.value = saved.warnings
  toast(`${saved.invoice.ref_code} is saved.`)
}
</script>

<template>
  <section class="space-y-5">
    <RouterLink
      :to="{ name: 'invoices', query: invoice ? { type: invoice.invoice_type } : {} }"
      class="back-link"><AppIcon name="back" :size="16" /> Invoices</RouterLink>
    <ErrorNote v-if="error" :text="error" />

    <template v-if="invoice">
      <DuplicateWarnings :warnings="warnings" kind="invoices" :saved="invoice.ref_code" />

      <div class="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 class="page-title flex flex-wrap items-center gap-3">
            <span class="font-mono">{{ invoice.ref_code }}</span>
            <InvoiceStatusBadge :status="invoice.status" :overdue="invoice.is_overdue" />
          </h1>
          <p class="mt-1 text-muted">
            {{ isSales ? 'Sales invoice to' : 'Purchase invoice from' }}
            <RouterLink :to="`/parties/${invoice.party.id}`" class="link">
              {{ invoice.party.name }}
            </RouterLink>
            ({{ invoice.party.code }}) · number {{ invoice.invoice_number }}
          </p>
        </div>
        <div class="flex flex-wrap gap-2">
          <RouterLink
            v-if="canPay"
            :to="{
              name: 'payment-new',
              query: {
                direction: isSales ? 'in' : 'out',
                party_id: invoice.party.id,
                invoice_id: invoice.id,
              },
            }"
            class="btn btn-primary sm:order-last"
          >
            Record {{ isSales ? 'receipt' : 'payment' }}
          </RouterLink>
          <button v-if="canEdit" class="btn btn-secondary" @click="editing = true">
            <AppIcon name="edit" :size="16" /> Edit
          </button>
          <button
            v-if="auth.canWrite && canCancel(invoice)"
            class="btn btn-danger-quiet"
            @click="confirmCancel(invoice, load)"
          >
            <AppIcon name="ban" :size="16" /> Cancel invoice
          </button>
        </div>
      </div>
      <p
        v-if="auth.canWrite && invoice.status !== 'cancelled' && Number(invoice.amount_paid) > 0"
        class="text-xs text-muted"
      >
        An invoice with payments allocated to it cannot be cancelled.
      </p>

      <dl class="facts card grid grid-cols-2 gap-5 p-5 sm:grid-cols-4">
        <div>
          <dt class="text-muted">Invoice date</dt>
          <dd>{{ day(invoice.invoice_date) }}</dd>
        </div>
        <div>
          <dt class="text-muted">Due date</dt>
          <dd>
            {{ day(invoice.due_date) }}
            <span v-if="invoice.is_overdue" class="text-danger-text">
              ({{ invoice.days_overdue }} days late)
            </span>
          </dd>
        </div>
        <div>
          <dt class="text-muted">Total</dt>
          <dd class="text-lg font-semibold tabular-nums">{{ money(invoice.total) }}</dd>
        </div>
        <div>
          <dt class="text-muted">Balance due</dt>
          <dd class="text-lg font-semibold tabular-nums">{{ money(invoice.balance) }}</dd>
        </div>
      </dl>

      <div class="card">
        <div class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>Item</th>
              <th class="num">Quantity</th>
              <th class="num">Unit price</th>
              <th class="num">Discount</th>
              <th class="num">Line total</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in invoice.items" :key="item.id">
              <td>{{ item.description }}</td>
              <td class="num">{{ Number(item.quantity) }}</td>
              <td class="num">{{ money(item.unit_price) }}</td>
              <td class="num">
                {{ Number(item.discount_pct) ? `${Number(item.discount_pct)}%` : '—' }}
              </td>
              <td class="num">{{ money(item.line_total) }}</td>
            </tr>
          </tbody>
        </table>
        </div>
        <dl class="ml-auto grid max-w-sm grid-cols-2 gap-y-1.5 border-t border-line px-5 py-4 tabular-nums">
          <dt class="text-muted">Subtotal</dt>
          <dd class="text-right">{{ money(invoice.subtotal) }}</dd>
          <dt class="text-muted">Discount</dt>
          <dd class="text-right">− {{ money(invoice.discount_amount) }}</dd>
          <dt class="text-muted">Tax at {{ Number(invoice.tax_pct) }}%</dt>
          <dd class="text-right">{{ money(invoice.tax_amount) }}</dd>
          <dt class="text-base font-semibold">Total</dt>
          <dd class="text-right text-base font-semibold">{{ money(invoice.total) }}</dd>
        </dl>
      </div>

      <div class="card p-5">
        <h2 class="card-title">{{ isSales ? 'Receipts' : 'Payments' }}</h2>
        <p v-if="invoice.allocations.length === 0" class="mt-2 text-muted">
          Nothing paid against this invoice yet.
        </p>
        <div v-else class="table-wrap mt-3"><table class="table table-flush">
          <thead>
            <tr>
              <th>Payment</th>
              <th>Date</th>
              <th>Method</th>
              <th class="num">Applied</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="allocation in invoice.allocations" :key="allocation.payment.id">
              <td>
                <RouterLink :to="`/payments/${allocation.payment.id}`" class="link ref">
                  {{ allocation.payment.ref_code }}
                </RouterLink>
              </td>
              <td>{{ day(allocation.payment_date) }}</td>
              <td>{{ METHOD_NAMES[allocation.method] }}</td>
              <td class="num">{{ money(allocation.amount) }}</td>
            </tr>
          </tbody>
        </table></div>
      </div>

      <p v-if="invoice.import_batch_id" class="text-xs text-muted">
        Imported in import #{{ invoice.import_batch_id }}.
      </p>
    </template>
    <PageSkeleton v-else-if="!error" />

    <InvoiceEditDialog
      v-if="editing && invoice"
      :invoice-id="invoice.id"
      :ref-code="invoice.ref_code"
      @saved="edited"
      @close="editing = false"
    />
  </section>
</template>
