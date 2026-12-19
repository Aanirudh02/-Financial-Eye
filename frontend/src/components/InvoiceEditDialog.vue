<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ApiError } from '../api/client'
import { getInvoice, type Invoice, type InvoiceSaved } from '../api/finance'
import AppDialog from './AppDialog.vue'
import ErrorNote from './ErrorNote.vue'
import InvoiceForm from './InvoiceForm.vue'

/** Always loads the invoice first: a list row has no line items and may be out of date. */
const props = defineProps<{ invoiceId: number; refCode: string }>()
const emit = defineEmits<{ saved: [result: InvoiceSaved]; close: [] }>()

const invoice = ref<Invoice | null>(null)
const error = ref<string | null>(null)
const busy = ref(false)

onMounted(async () => {
  try {
    invoice.value = await getInvoice(props.invoiceId)
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not load the invoice'
  }
})
</script>

<template>
  <AppDialog :title="`Edit ${refCode}`" size="lg" :busy="busy" @close="emit('close')">
    <ErrorNote v-if="error" :text="error" />
    <InvoiceForm
      v-else-if="invoice"
      :invoice="invoice"
      @busy="busy = $event"
      @saved="emit('saved', $event)"
      @cancel="emit('close')"
    />
    <div v-else class="skeleton h-96 w-full" />
  </AppDialog>
</template>
