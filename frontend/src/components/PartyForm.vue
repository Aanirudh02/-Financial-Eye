<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ApiError } from '../api/client'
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

const input =
  'mt-1 w-full rounded border border-slate-300 px-3 py-2 focus:border-slate-500 focus:outline-none disabled:bg-slate-100 disabled:text-slate-500'
</script>

<template>
  <form class="rounded-lg border border-slate-200 bg-white p-6" @submit.prevent="submit">
    <h3 class="font-medium">{{ party ? `Edit ${party.code}` : 'New party' }}</h3>

    <div class="mt-4 grid gap-4 sm:grid-cols-2">
      <label class="block text-sm">
        <span class="text-slate-700">Type</span>
        <select v-model="form.party_type" :disabled="!!party" :class="input">
          <option value="customer">Customer</option>
          <option value="supplier">Supplier</option>
        </select>
      </label>
      <label class="block text-sm">
        <span class="text-slate-700">Code</span>
        <input
          v-model="form.code"
          :disabled="!!party"
          required
          maxlength="32"
          placeholder="C001"
          :class="input"
        />
      </label>
      <label class="block text-sm sm:col-span-2">
        <span class="text-slate-700">Name</span>
        <input v-model="form.name" required maxlength="200" :class="input" />
      </label>
      <label class="block text-sm">
        <span class="text-slate-700">Tax ID <span class="text-slate-400">(optional)</span></span>
        <input v-model="form.tax_id" maxlength="32" :class="input" />
      </label>
      <label class="block text-sm">
        <span class="text-slate-700">Phone <span class="text-slate-400">(optional)</span></span>
        <input v-model="form.phone" maxlength="32" :class="input" />
      </label>
      <label class="block text-sm sm:col-span-2">
        <span class="text-slate-700">Email <span class="text-slate-400">(optional)</span></span>
        <input v-model="form.email" type="email" maxlength="254" :class="input" />
      </label>
    </div>
    <p v-if="party" class="mt-2 text-xs text-slate-500">
      Type and code cannot change after creation, because invoices and imports refer to them.
    </p>

    <p v-if="error" role="alert" class="mt-4 text-sm text-red-700">{{ error }}</p>

    <div class="mt-6 flex gap-3">
      <button
        type="submit"
        :disabled="busy"
        class="rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
      >
        {{ busy ? 'Saving…' : 'Save' }}
      </button>
      <button
        type="button"
        class="rounded border border-slate-300 px-4 py-2 text-sm hover:bg-slate-50"
        @click="emit('cancel')"
      >
        Cancel
      </button>
    </div>
  </form>
</template>
