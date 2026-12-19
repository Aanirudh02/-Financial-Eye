<script setup lang="ts">
import { RouterLink, useRoute, useRouter } from 'vue-router'
import type { InvoiceSaved } from '../api/finance'
import AppIcon from '../components/AppIcon.vue'
import InvoiceForm from '../components/InvoiceForm.vue'
import { toast } from '../ui/feedback'
import { keepWarnings } from '../ui/invoices'

/** A new invoice. Editing one happens in a dialog (InvoiceEditDialog). */
const route = useRoute()
const router = useRouter()
const type = route.query.type === 'purchase' ? 'purchase' : 'sales'
const partyId = route.query.party_id ? Number(route.query.party_id) : null

async function saved({ invoice, warnings }: InvoiceSaved) {
  keepWarnings(warnings)
  toast(`${invoice.ref_code} is saved.`)
  await router.push(`/invoices/${invoice.id}`)
}
</script>

<template>
  <section class="mx-auto max-w-5xl space-y-5">
    <div>
      <RouterLink to="/invoices" class="back-link">
        <AppIcon name="back" :size="16" /> Invoices
      </RouterLink>
      <h1 class="page-title mt-2">New invoice</h1>
    </div>
    <div class="card p-6">
      <InvoiceForm
        :default-type="type"
        :default-party-id="partyId"
        @saved="saved"
        @cancel="router.push('/invoices')"
      />
    </div>
  </section>
</template>
