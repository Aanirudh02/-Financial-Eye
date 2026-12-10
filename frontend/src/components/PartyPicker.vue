<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { listParties, type Party, type PartyType } from '../api/parties'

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
      const all = await listParties({ type: props.type, page_size: 100 })
      const chosen = all.items.find((p) => p.id === partyId.value)
      if (chosen) options.value = [chosen, ...page.items]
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

const input =
  'mt-1 w-full rounded border border-slate-300 px-3 py-2 focus:border-slate-500 focus:outline-none disabled:bg-slate-100 disabled:text-slate-500'
</script>

<template>
  <div class="grid gap-2 sm:grid-cols-[1fr_2fr]">
    <input
      v-model="search"
      type="search"
      :disabled="disabled"
      :placeholder="`Search ${type}s`"
      :aria-label="`Search ${type}s`"
      :class="input"
    />
    <select v-model="partyId" required :disabled="disabled" :class="input">
      <option :value="null" disabled>Choose a {{ type }}</option>
      <option v-for="party in options" :key="party.id" :value="party.id">
        {{ party.code }} — {{ party.name }}
      </option>
    </select>
    <p v-if="error" role="alert" class="text-sm text-red-700 sm:col-span-2">{{ error }}</p>
  </div>
</template>
