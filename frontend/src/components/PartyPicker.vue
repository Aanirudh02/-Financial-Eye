<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import ErrorNote from './ErrorNote.vue'
import { getParty, listParties, type Party, type PartyType } from '../api/parties'

const props = defineProps<{ type: PartyType; disabled?: boolean }>()
const partyId = defineModel<number | null>({ required: true })

const search = ref('')
const options = ref<Party[]>([])
const error = ref<string | null>(null)

async function load() {
  error.value = null
  try {
    const page = await listParties({
      type: props.type,
      q: search.value.trim() || undefined,
      page_size: 100,
    })
    options.value = page.items
    // keep the chosen party visible even when the search would hide it
    if (partyId.value && !page.items.some((p) => p.id === partyId.value)) {
      const chosen = await getParty(partyId.value)
      if (chosen.party_type === props.type) options.value = [chosen, ...page.items]
      else partyId.value = null // e.g. a link that names a supplier for money received
    }
  } catch {
    error.value = 'Could not load parties'
  }
}

let timer: ReturnType<typeof setTimeout> | undefined
watch(search, () => {
  clearTimeout(timer)
  timer = setTimeout(load, 300)
})
watch(() => props.type, load)
onMounted(load)

</script>

<template>
  <div class="grid gap-2 sm:grid-cols-[1fr_2fr]">
    <input
      v-model="search"
      type="search"
      :disabled="disabled"
      :placeholder="`Search ${type}s`"
      :aria-label="`Search ${type}s`"
      class="input"
    />
    <select
      v-model="partyId"
      :aria-label="type === 'customer' ? 'Customer' : 'Supplier'"
      required
      :disabled="disabled"
      class="input"
    >
      <option :value="null" disabled>Choose a {{ type }}</option>
      <option v-for="party in options" :key="party.id" :value="party.id">
        {{ party.code }} — {{ party.name }}
      </option>
    </select>
    <ErrorNote v-if="error" :text="error" class="sm:col-span-2" />
  </div>
</template>
