<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, useId } from 'vue'
import AppIcon from './AppIcon.vue'

/** A modal built on the browser's own <dialog>: it keeps the focus inside, closes on Escape and
 * hands the focus back. Show it with v-if; clicking outside does not close it, so a half-filled
 * form is not lost by a stray click. */
const props = defineProps<{ title: string; size?: 'sm' | 'md' | 'lg'; busy?: boolean }>()
const emit = defineEmits<{ close: [] }>()

const widths = { sm: '28rem', md: '40rem', lg: '60rem' }
const titleId = useId()
const element = ref<HTMLDialogElement | null>(null)
onMounted(() => element.value?.showModal())
onBeforeUnmount(() => element.value?.close())

const close = () => {
  if (!props.busy) emit('close')
}
</script>

<template>
  <Teleport to="body">
    <dialog
      ref="element"
      class="dialog app-chrome"
      :style="{ maxWidth: widths[size ?? 'md'] }"
      :aria-labelledby="titleId"
      @cancel.self.prevent="close"
    >
      <header class="flex items-center justify-between gap-4 border-b border-line px-6 py-4">
        <h2 :id="titleId" class="font-display text-lg font-semibold">{{ title }}</h2>
        <button type="button" class="btn-icon -mr-2" aria-label="Close" :disabled="busy" @click="close">
          <AppIcon name="close" />
        </button>
      </header>
      <div class="min-h-0 overflow-y-auto px-6 py-5"><slot /></div>
    </dialog>
  </Teleport>
</template>
