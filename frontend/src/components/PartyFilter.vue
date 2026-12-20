<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { getParty, listParties, type Party, type PartyType } from '../api/parties'

/** Chooses one party, or none, to limit a list. `type` limits the choice to customers or suppliers. */
const props = defineProps<{ type?: PartyType; label: string }>()
const partyId = defineModel<number | null>({ required: true })

const search = ref('')
const options = ref<Party[]>([])
const failed = ref(false)

async function load() {
  failed.value = false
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
      if (!props.type || chosen.party_type === props.type) options.value = [chosen, ...page.items]
      else partyId.value = null
    }
  } catch {
    failed.value = true
  }
}

let timer: ReturnType<typeof setTimeout> | undefined
watch(search, () => {
  clearTimeout(timer)
  timer = setTimeout(load, 300)
})
watch(() => props.type, load)
onMounted(load)

function choose(event: Event) {
  const value = (event.target as HTMLSelectElement).value
  partyId.value = value ? Number(value) : null
}
</script>

<template>
  <div class="grid gap-2 sm:grid-cols-[1fr_2fr]">
    <input
      v-model="search"
      type="search"
      :placeholder="`Search ${label}`"
      :aria-label="`Search ${label}`"
      class="input"
    />
    <select :value="partyId ?? ''" :aria-label="label" class="input" @change="choose">
      <option value="">Any {{ label.toLowerCase() }}</option>
      <option v-for="party in options" :key="party.id" :value="party.id">
        {{ party.code }} — {{ party.name }}
      </option>
    </select>
    <p v-if="failed" role="alert" class="text-sm text-danger-text sm:col-span-2">
      Could not load the list; try again.
    </p>
  </div>
</template>
