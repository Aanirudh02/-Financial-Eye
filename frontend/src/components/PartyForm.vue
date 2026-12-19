<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ApiError } from '../api/client'
import ErrorNote from './ErrorNote.vue'
import { createParty, updateParty, type Party, type PartyType } from '../api/parties'

const props = defineProps<{
  /** The party to edit; omit to create a new one. */
  party?: Party
  defaultType?: PartyType
}>()

const emit = defineEmits<{ saved: [party: Party]; cancel: [] }>()

const form = reactive({
  party_type: props.party?.party_type ?? props.defaultType ?? 'customer',
  code: props.party?.code ?? '',
  name: props.party?.name ?? '',
  tax_id: props.party?.tax_id ?? '',
  email: props.party?.email ?? '',
  phone: props.party?.phone ?? '',
  is_related_party: props.party?.is_related_party ?? false,
  related_note: props.party?.related_note ?? '',
})
const error = ref<string | null>(null)
const busy = ref(false)

const blankToNull = (value: string) => value.trim() || null

async function submit() {
  busy.value = true
  error.value = null
  const details = {
    name: form.name,
    tax_id: blankToNull(form.tax_id),
    email: blankToNull(form.email),
    phone: blankToNull(form.phone),
    is_related_party: form.is_related_party,
    related_note: form.is_related_party ? blankToNull(form.related_note) : null,
  }
  try {
    const saved = props.party
      ? await updateParty(props.party.id, details)
      : await createParty({ ...details, party_type: form.party_type, code: form.code })
    emit('saved', saved)
  } catch (e) {
    error.value =
      e instanceof ApiError && e.status === 422
        ? 'Please check the fields: codes use letters, digits, - and _ only, and the email must be valid.'
        : e instanceof ApiError
          ? e.message
          : 'Could not save'
  } finally {
    busy.value = false
  }
}

</script>

<template>
  <form @submit.prevent="submit">
    <div class="grid gap-4 sm:grid-cols-2">
      <label class="field">
        <span class="field-label">Type</span>
        <select v-model="form.party_type" :disabled="!!party" class="input">
          <option value="customer">Customer</option>
          <option value="supplier">Supplier</option>
        </select>
      </label>
      <label class="field">
        <span class="field-label">Code</span>
        <input
          v-model="form.code"
          :disabled="!!party"
          :autofocus="!party"
          required
          maxlength="32"
          placeholder="C001"
          class="input"
        />
      </label>
      <label class="field sm:col-span-2">
        <span class="field-label">Name</span>
        <input
          v-model="form.name"
          :autofocus="!!party"
          required
          maxlength="200"
          placeholder="Sharma Electricals"
          class="input"
        />
      </label>
      <label class="field">
        <span class="field-label">Tax ID <span class="optional">(optional)</span></span>
        <input v-model="form.tax_id" maxlength="32" placeholder="GSTIN or similar" class="input" />
      </label>
      <label class="field">
        <span class="field-label">Phone <span class="optional">(optional)</span></span>
        <input v-model="form.phone" maxlength="32" placeholder="+91 98765 43210" class="input" />
      </label>
      <label class="field sm:col-span-2">
        <span class="field-label">Email <span class="optional">(optional)</span></span>
        <input
          v-model="form.email"
          type="email"
          maxlength="254"
          placeholder="accounts@company.com"
          class="input"
        />
      </label>
      <div class="sm:col-span-2 rounded-xl border border-line bg-subtle p-3">
        <label class="flex items-start gap-3">
          <input v-model="form.is_related_party" type="checkbox" class="mt-1 size-4 accent-brand" />
          <span>
            <span class="font-medium text-ink">A related party</span>
            <span class="block text-xs text-muted">
              For example a director's family business. Invoices from or to a related party that
              are larger than usual are flagged for a second look.
            </span>
          </span>
        </label>
        <label v-if="form.is_related_party" class="field mt-3">
          <span class="field-label">How are they related? <span class="optional">(optional)</span></span>
          <input
            v-model="form.related_note"
            maxlength="500"
            placeholder="Brother of the owner"
            class="input"
          />
        </label>
      </div>
    </div>
    <p v-if="party" class="mt-3 text-xs text-muted">
      Type and code cannot change after creation, because invoices and imports refer to them.
    </p>
    <ErrorNote v-if="error" :text="error" class="mt-4" />

    <div class="mt-6 flex justify-end gap-2">
      <button type="button" class="btn btn-secondary" :disabled="busy" @click="emit('cancel')">
        Cancel
      </button>
      <button type="submit" :disabled="busy" class="btn btn-primary">
        {{ busy ? 'Saving…' : party ? 'Save changes' : 'Add party' }}
      </button>
    </div>
  </form>
</template>
