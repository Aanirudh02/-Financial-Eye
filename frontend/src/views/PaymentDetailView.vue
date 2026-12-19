<script setup lang="ts">
import AppIcon from '../components/AppIcon.vue'
import PageSkeleton from '../components/PageSkeleton.vue'
import { ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import ErrorNote from '../components/ErrorNote.vue'
import { ApiError } from '../api/client'
import { getPayment, type DuplicateWarning, type Payment, METHOD_NAMES } from '../api/finance'
import DuplicateWarnings from '../components/DuplicateWarnings.vue'
import { day, money } from '../format'
import { takeWarnings } from '../ui/invoices'

const route = useRoute()
const payment = ref<Payment | null>(null)
const error = ref<string | null>(null)
const warnings = ref<DuplicateWarning[]>([])

async function load() {
  error.value = null
  warnings.value = takeWarnings()
  try {
    payment.value = await getPayment(Number(route.params.id))
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not load the payment'
  }
}
watch(() => route.params.id, load, { immediate: true })
</script>

<template>
  <section class="space-y-5">
    <RouterLink to="/payments" class="back-link"><AppIcon name="back" :size="16" /> Payments</RouterLink>
    <ErrorNote v-if="error" :text="error" />

    <template v-if="payment">
      <DuplicateWarnings :warnings="warnings" kind="payments" :saved="payment.ref_code" />

      <div>
        <h1 class="page-title font-mono">{{ payment.ref_code }}</h1>
        <p class="mt-1 text-muted">
          {{ payment.direction === 'in' ? 'Received from' : 'Paid to' }}
          <RouterLink :to="`/parties/${payment.party.id}`" class="link">
            {{ payment.party.name }}
          </RouterLink>
        </p>
      </div>

      <dl class="facts card grid grid-cols-2 gap-5 p-5 sm:grid-cols-3">
        <div>
          <dt class="text-muted">Date</dt>
          <dd>{{ day(payment.payment_date) }}</dd>
        </div>
        <div>
          <dt class="text-muted">Amount</dt>
          <dd class="text-lg font-semibold tabular-nums">{{ money(payment.amount) }}</dd>
        </div>
        <div>
          <dt class="text-muted">Method</dt>
          <dd>{{ METHOD_NAMES[payment.method] }}</dd>
        </div>
        <div>
          <dt class="text-muted">Reference</dt>
          <dd class="font-mono">{{ payment.external_reference ?? '—' }}</dd>
        </div>
        <div>
          <dt class="text-muted">Unallocated</dt>
          <dd class="tabular-nums" :class="Number(payment.unallocated) > 0 ? 'text-warn-text' : ''">
            {{ money(payment.unallocated) }}
          </dd>
        </div>
        <div>
          <dt class="text-muted">Bank statement</dt>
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

      <div class="card p-6">
        <h2 class="card-title">Applied to invoices</h2>
        <p v-if="payment.allocations.length === 0" class="mt-2 text-muted">
          Not applied to any invoice. An unallocated payment can be an advance, or a payment made
          twice.
        </p>
        <div v-else class="table-wrap mt-3"><table class="table table-flush">
          <thead>
            <tr>
              <th>Invoice</th>
              <th>Number</th>
              <th class="num">Applied</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="allocation in payment.allocations" :key="allocation.invoice.id">
              <td>
                <RouterLink :to="`/invoices/${allocation.invoice.id}`" class="link ref">
                  {{ allocation.invoice.ref_code }}
                </RouterLink>
              </td>
              <td>{{ allocation.invoice_number }}</td>
              <td class="num">{{ money(allocation.amount) }}</td>
            </tr>
          </tbody>
        </table></div>
      </div>

      <p v-if="payment.import_batch_id" class="text-xs text-muted">
        Imported in import #{{ payment.import_batch_id }}.
      </p>
    </template>
    <PageSkeleton v-else-if="!error" />
  </section>
</template>
