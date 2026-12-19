<script setup lang="ts">
import AppIcon from '../components/AppIcon.vue'
import { onMounted, ref } from 'vue'
import { askAssistant, assistantStatus, type AiResult, type AssistantStatus } from '../api/ai'
import ErrorNote from '../components/ErrorNote.vue'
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
  <section class="mx-auto max-w-4xl space-y-5">
    <div>
      <h1 class="page-title">Assistant</h1>
      <p class="page-note">
        Ask about this company's sales, purchases, balances, parties and alerts. The answer uses
        only figures looked up in this company's records, and is checked before it is shown.
      </p>
    </div>

    <p v-if="status && !status.available" class="notice notice-warn">
      <AppIcon name="info" class="mt-0.5" />
      AI is not set up on this server, so questions are off. Explanations and reports still work
      with standard texts.
    </p>

    <form v-if="status?.available" class="card p-5" @submit.prevent="ask">
      <label>
        <span class="sr-only">Your question</span>
        <textarea
          v-model="question"
          rows="3"
          maxlength="500"
          placeholder="Ask a question about this company's records"
          class="input !px-4 !py-3 !text-base"
          @keydown.enter.exact.prevent="ask"
        />
      </label>
      <div class="mt-3 flex flex-wrap items-center justify-between gap-3">
        <span class="text-xs text-muted">
          {{ status.used_today }} of {{ status.daily_cap }} AI requests used today ·
          {{ status.model }}
        </span>
        <button :disabled="asking || question.trim().length < 3" class="btn btn-primary">
          <AppIcon name="spark" :size="16" /> {{ asking ? 'Thinking…' : 'Ask' }}
        </button>
      </div>
      <div class="mt-4 flex flex-wrap gap-2 border-t border-line pt-4">
        <button
          v-for="example in EXAMPLES"
          :key="example"
          type="button"
          class="rounded-full border border-line px-3 py-1.5 text-left text-ink2 transition-colors hover:border-line-strong hover:bg-subtle"
          @click="question = example"
        >
          {{ example }}
        </button>
      </div>
    </form>

    <div v-if="asking" role="status" class="card space-y-3 p-5">
      <p class="text-muted">
        Looking up the figures and checking the answer; this can take up to a minute.
      </p>
      <div class="skeleton h-4 w-3/4" />
      <div class="skeleton h-4 w-1/2" />
    </div>
    <ErrorNote v-if="error" :text="error" />

    <article
      v-for="(exchange, index) in exchanges"
      :key="exchanges.length - index"
      class="card space-y-3 p-6"
    >
      <h2 class="card-title">{{ exchange.question }}</h2>
      <AiText :result="exchange.answer" />
    </article>
  </section>
</template>
