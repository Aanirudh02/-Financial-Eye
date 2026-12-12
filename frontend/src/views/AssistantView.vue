<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { askAssistant, assistantStatus, type AiResult, type AssistantStatus } from '../api/ai'
import { ApiError } from '../api/client'
import AiText from '../components/AiText.vue'

interface Exchange {
  question: string
  answer: AiResult
}

const EXAMPLES = [
  'How much do customers owe us, and how much of it is overdue?',
  'Which open alerts have the highest risk?',
  'Who were our five largest suppliers this year?',
  'Compare sales in the first and second half of 2025.',
]

const status = ref<AssistantStatus | null>(null)
const question = ref('')
const asking = ref(false)
const error = ref<string | null>(null)
// this tab only; nothing is kept when the page is left
const exchanges = ref<Exchange[]>([])

onMounted(async () => {
  try {
    status.value = await assistantStatus()
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'Could not reach the server'
  }
})

async function ask() {
  const text = question.value.trim()
  if (text.length < 3 || asking.value) return
  asking.value = true
  error.value = null
  try {
    const answer = await askAssistant(text)
    exchanges.value.unshift({ question: text, answer })
    question.value = ''
    if (status.value) status.value.used_today += 1
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : 'The question could not be answered'
  } finally {
    asking.value = false
  }
}
</script>

<template>
  <section class="space-y-4">
    <div>
      <h2 class="text-lg font-medium">Assistant</h2>
      <p class="text-sm text-slate-600">
        Ask about this company's sales, purchases, balances, parties and alerts. The answer uses
        only figures looked up in this company's records, and is checked before it is shown.
      </p>
    </div>

    <p
      v-if="status && !status.available"
      class="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900"
    >
      AI is not set up on this server, so questions are off. Explanations and reports still work
      with standard texts.
    </p>

    <form
      v-if="status?.available"
      class="space-y-2 rounded-lg border border-slate-200 bg-white p-6"
      @submit.prevent="ask"
    >
      <label class="flex flex-col gap-1 text-sm">
        <span class="text-slate-600">Your question</span>
        <textarea
          v-model="question"
          rows="2"
          maxlength="500"
          class="rounded border border-slate-300 px-2 py-1.5"
          @keydown.enter.exact.prevent="ask"
        />
      </label>
      <div class="flex flex-wrap items-center justify-between gap-2 text-sm">
        <button
          :disabled="asking || question.trim().length < 3"
          class="rounded bg-slate-900 px-3 py-1.5 text-white hover:bg-slate-700 disabled:opacity-40"
        >
          {{ asking ? 'Thinking…' : 'Ask' }}
        </button>
        <span class="text-xs text-slate-500">
          {{ status.used_today }} of {{ status.daily_cap }} AI requests used today ·
          {{ status.model }}
        </span>
      </div>
      <div class="flex flex-wrap gap-2 pt-1">
        <button
          v-for="example in EXAMPLES"
          :key="example"
          type="button"
          class="rounded-full border border-slate-200 px-3 py-1 text-xs text-slate-600 hover:bg-slate-50"
          @click="question = example"
        >
          {{ example }}
        </button>
      </div>
    </form>

    <p v-if="asking" class="text-sm text-slate-500">
      Looking up the figures and checking the answer; this can take up to a minute.
    </p>
    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>

    <article
      v-for="(exchange, index) in exchanges"
      :key="exchanges.length - index"
      class="space-y-3 rounded-lg border border-slate-200 bg-white p-6"
    >
      <p class="font-medium">{{ exchange.question }}</p>
      <AiText :result="exchange.answer" />
    </article>
  </section>
</template>
