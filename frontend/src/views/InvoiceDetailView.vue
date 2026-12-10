<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ApiError } from '../api/client'
import { cancelInvoice, getInvoice, type DuplicateWarning, type Invoice } from '../api/finance'
import DuplicateWarnings from '../components/DuplicateWarnings.vue'
import InvoiceStatusBadge from '../components/InvoiceStatusBadge.vue'
import { day, money } from '../format'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const route = useRoute()

const invoice = ref<Invoice | null>(null)
const error = ref<string | null>(null)
const actionError = ref<string | null>(null)
const warnings = ref<DuplicateWarning[]>([])

async function load() {
  error.value = null
  actionError.value = null
  // warnings from the save that led here are shown once
  warnings.value = JSON.parse(sessionStorage.getItem('financial-eye.warnings') ?? '[]')
  sessionStorage.removeItem('financial-eye.warnings')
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
const canCancel = computed(
  () => auth.canWrite && invoice.value?.status === 'unpaid' && Number(invoice.value.amount_paid) === 0,
)

async function cancel() {
  if (!invoice.value) return
  if (!confirm(`Cancel ${invoice.value.ref_code}? It stays on record but no longer counts.`)) return
  actionError.value = null
  try {
    invoice.value = await cancelInvoice(invoice.value.id)
    warnings.value = []
  } catch (e) {
    actionError.value = e instanceof ApiError ? e.message : 'Could not cancel the invoice'
  }
}

const button =
  'rounded border border-slate-300 bg-white px-4 py-2 text-sm font-medium hover:bg-slate-50'
</script>

<template>
  <section class="space-y-4">
    <RouterLink
      :to="{ name: 'invoices', query: invoice ? { type: invoice.invoice_type } : {} }"
      class="text-sm text-slate-600 underline"
    >
      ← Invoices
    </RouterLink>
    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <template v-if="invoice">
      <DuplicateWarnings :warnings="warnings" kind="invoices" :saved="invoice.ref_code" />

      <div class="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 class="flex items-center gap-3 text-lg font-medium">
            <span class="font-mono">{{ invoice.ref_code }}</span>
            <InvoiceStatusBadge :status="invoice.status" :overdue="invoice.is_overdue" />
          </h2>
          <p class="mt-1 text-sm text-slate-600">
            {{ isSales ? 'Sales invoice to' : 'Purchase invoice from' }}
            <RouterLink :to="`/parties/${invoice.party.id}`" class="underline">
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
            class="rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700"
          >
            Record {{ isSales ? 'receipt' : 'payment' }}
          </RouterLink>
          <RouterLink v-if="canEdit" :to="`/invoices/${invoice.id}/edit`" :class="button">
            Edit
          </RouterLink>
          <button v-if="canCancel" :class="button" @click="cancel">Cancel invoice</button>
        </div>
      </div>
      <p v-if="actionError" role="alert" class="text-sm text-red-700">{{ actionError }}</p>
      <p
        v-if="auth.canWrite && invoice.status !== 'cancelled' && Number(invoice.amount_paid) > 0"
        class="text-xs text-slate-500"
      >
        An invoice with payments allocated to it cannot be cancelled.
      </p>

      <dl class="grid gap-4 rounded-lg border border-slate-200 bg-white p-6 text-sm sm:grid-cols-4">
        <div>
          <dt class="text-slate-500">Invoice date</dt>
          <dd>{{ day(invoice.invoice_date) }}</dd>
        </div>
        <div>
          <dt class="text-slate-500">Due date</dt>
          <dd>
            {{ day(invoice.due_date) }}
            <span v-if="invoice.is_overdue" class="text-red-700">
              ({{ invoice.days_overdue }} days late)
            </span>
          </dd>
        </div>
        <div>
          <dt class="text-slate-500">Total</dt>
          <dd class="tabular-nums">{{ money(invoice.total) }}</dd>
        </div>
        <div>
          <dt class="text-slate-500">Balance due</dt>
          <dd class="font-medium tabular-nums">{{ money(invoice.balance) }}</dd>
        </div>
      </dl>

      <div class="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table class="w-full text-left text-sm">
          <thead class="border-b border-slate-200 bg-slate-50 text-slate-600">
            <tr>
              <th class="px-4 py-2 font-medium">Item</th>
              <th class="px-4 py-2 text-right font-medium">Quantity</th>
              <th class="px-4 py-2 text-right font-medium">Unit price</th>
              <th class="px-4 py-2 text-right font-medium">Discount</th>
              <th class="px-4 py-2 text-right font-medium">Line total</th>
            </tr>
          </thead>
          <tbody class="tabular-nums">
            <tr v-for="item in invoice.items" :key="item.id" class="border-b border-slate-100">
              <td class="px-4 py-2">{{ item.description }}</td>
              <td class="px-4 py-2 text-right">{{ Number(item.quantity) }}</td>
              <td class="px-4 py-2 text-right">{{ money(item.unit_price) }}</td>
              <td class="px-4 py-2 text-right">
                {{ Number(item.discount_pct) ? `${Number(item.discount_pct)}%` : '—' }}
              </td>
              <td class="px-4 py-2 text-right">{{ money(item.line_total) }}</td>
            </tr>
          </tbody>
          <tfoot class="tabular-nums">
            <tr>
              <td colspan="4" class="px-4 pt-3 text-right text-slate-600">Subtotal</td>
              <td class="px-4 pt-3 text-right">{{ money(invoice.subtotal) }}</td>
            </tr>
            <tr>
              <td colspan="4" class="px-4 text-right text-slate-600">Discount</td>
              <td class="px-4 text-right">− {{ money(invoice.discount_amount) }}</td>
            </tr>
            <tr>
              <td colspan="4" class="px-4 text-right text-slate-600">
                Tax at {{ Number(invoice.tax_pct) }}%
              </td>
              <td class="px-4 text-right">{{ money(invoice.tax_amount) }}</td>
            </tr>
            <tr>
              <td colspan="4" class="px-4 pb-3 text-right font-medium">Total</td>
              <td class="px-4 pb-3 text-right font-medium">{{ money(invoice.total) }}</td>
            </tr>
          </tfoot>
        </table>
      </div>

      <div class="rounded-lg border border-slate-200 bg-white p-6">
        <h3 class="font-medium">{{ isSales ? 'Receipts' : 'Payments' }}</h3>
        <p v-if="invoice.allocations.length === 0" class="mt-2 text-sm text-slate-500">
          Nothing paid against this invoice yet.
        </p>
        <table v-else class="mt-3 w-full text-left text-sm">
          <thead class="text-slate-600">
            <tr>
              <th class="py-1 font-medium">Payment</th>
              <th class="py-1 font-medium">Date</th>
              <th class="py-1 font-medium">Method</th>
              <th class="py-1 text-right font-medium">Applied</th>
            </tr>
          </thead>
          <tbody class="tabular-nums">
            <tr v-for="allocation in invoice.allocations" :key="allocation.payment.id">
              <td class="py-1 font-mono">
                <RouterLink :to="`/payments/${allocation.payment.id}`" class="underline">
                  {{ allocation.payment.ref_code }}
                </RouterLink>
              </td>
              <td class="py-1">{{ day(allocation.payment_date) }}</td>
              <td class="py-1 uppercase">{{ allocation.method }}</td>
              <td class="py-1 text-right">{{ money(allocation.amount) }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <p v-if="invoice.import_batch_id" class="text-xs text-slate-500">
        Imported in import #{{ invoice.import_batch_id }}.
      </p>
    </template>
  </section>
</template>
