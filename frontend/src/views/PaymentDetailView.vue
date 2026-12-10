<script setup lang="ts">
import { ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ApiError } from '../api/client'
import { getPayment, type DuplicateWarning, type Payment } from '../api/finance'
import DuplicateWarnings from '../components/DuplicateWarnings.vue'
import { day, money } from '../format'

const route = useRoute()
const payment = ref<Payment | null>(null)
const error = ref<string | null>(null)
const warnings = ref<DuplicateWarning[]>([])

async function load() {
  error.value = null
  warnings.value = JSON.parse(sessionStorage.getItem('financial-eye.warnings') ?? '[]')
  sessionStorage.removeItem('financial-eye.warnings')
  try {
    payment.value = await getPayment(Number(route.params.id))
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not load the payment'
  }
}
watch(() => route.params.id, load, { immediate: true })

const methodNames: Record<string, string> = {
  bank: 'Bank transfer',
  upi: 'UPI',
  cheque: 'Cheque',
  card: 'Card',
  cash: 'Cash',
}
</script>

<template>
  <section class="space-y-4">
    <RouterLink to="/payments" class="text-sm text-slate-600 underline">← Payments</RouterLink>
    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <template v-if="payment">
      <DuplicateWarnings :warnings="warnings" kind="payments" :saved="payment.ref_code" />

      <div>
        <h2 class="text-lg font-medium">
          <span class="font-mono">{{ payment.ref_code }}</span>
          <span class="ml-2 text-base font-normal text-slate-600">
            {{ payment.direction === 'in' ? 'received from' : 'paid to' }}
            <RouterLink :to="`/parties/${payment.party.id}`" class="underline">
              {{ payment.party.name }}
            </RouterLink>
          </span>
        </h2>
      </div>

      <dl class="grid gap-4 rounded-lg border border-slate-200 bg-white p-6 text-sm sm:grid-cols-3">
        <div>
          <dt class="text-slate-500">Date</dt>
          <dd>{{ day(payment.payment_date) }}</dd>
        </div>
        <div>
          <dt class="text-slate-500">Amount</dt>
          <dd class="font-medium tabular-nums">{{ money(payment.amount) }}</dd>
        </div>
        <div>
          <dt class="text-slate-500">Method</dt>
          <dd>{{ methodNames[payment.method] }}</dd>
        </div>
        <div>
          <dt class="text-slate-500">Reference</dt>
          <dd class="font-mono">{{ payment.external_reference ?? '—' }}</dd>
        </div>
        <div>
          <dt class="text-slate-500">Unallocated</dt>
          <dd class="tabular-nums" :class="Number(payment.unallocated) > 0 ? 'text-amber-800' : ''">
            {{ money(payment.unallocated) }}
          </dd>
        </div>
        <div>
          <dt class="text-slate-500">Bank statement</dt>
          <dd>
            <template v-if="payment.bank_transaction">
              matched to
              <span class="font-mono">{{ payment.bank_transaction.ref_code }}</span>
            </template>
            <template v-else-if="payment.method === 'cash'">cash, not banked</template>
            <template v-else>not matched yet</template>
          </dd>
        </div>
      </dl>

      <div class="rounded-lg border border-slate-200 bg-white p-6">
        <h3 class="font-medium">Applied to invoices</h3>
        <p v-if="payment.allocations.length === 0" class="mt-2 text-sm text-slate-500">
          Not applied to any invoice. An unallocated payment can be an advance, or a payment made
          twice.
        </p>
        <table v-else class="mt-3 w-full text-left text-sm">
          <thead class="text-slate-600">
            <tr>
              <th class="py-1 font-medium">Invoice</th>
              <th class="py-1 font-medium">Number</th>
              <th class="py-1 text-right font-medium">Applied</th>
            </tr>
          </thead>
          <tbody class="tabular-nums">
            <tr v-for="allocation in payment.allocations" :key="allocation.invoice.id">
              <td class="py-1 font-mono">
                <RouterLink :to="`/invoices/${allocation.invoice.id}`" class="underline">
                  {{ allocation.invoice.ref_code }}
                </RouterLink>
              </td>
              <td class="py-1">{{ allocation.invoice_number }}</td>
              <td class="py-1 text-right">{{ money(allocation.amount) }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <p v-if="payment.import_batch_id" class="text-xs text-slate-500">
        Imported in import #{{ payment.import_batch_id }}.
      </p>
    </template>
  </section>
</template>
