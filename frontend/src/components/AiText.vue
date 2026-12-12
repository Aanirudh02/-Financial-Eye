<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { recordLink, type AiResult } from '../api/ai'

/** An AI text or its standard (template) replacement, with numbered citations as links.
 * Everything is rendered as text: Vue escapes it, and nothing here uses v-html. */
const props = defineProps<{ result: AiResult }>()

const byCode = computed(() => new Map(props.result.citations.map((c) => [c.ref_code, c])))
const citesOf = (codes: string[]) =>
  [...new Set(codes)].map((code) => byCode.value.get(code)).filter((c) => c !== undefined)
</script>

<template>
  <div class="space-y-3 text-sm">
    <p
      v-if="result.notice"
      class="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-amber-900 print:hidden"
    >
      {{ result.notice }}
    </p>
    <p class="whitespace-pre-line">{{ result.text.summary }}</p>
    <ul v-if="result.text.points.length" class="list-disc space-y-1 pl-5">
      <li v-for="(point, index) in result.text.points" :key="index">
        {{ point.text }}
        <span v-for="cite in citesOf(point.cites)" :key="cite.ref_code" class="ml-1 text-xs">
          <RouterLink :to="recordLink(cite)" class="text-blue-700 underline" :title="cite.ref_code">
            [{{ cite.number }}]
          </RouterLink>
        </span>
      </li>
    </ul>
    <ul v-if="result.text.caveats.length" class="space-y-0.5 text-slate-600">
      <li v-for="(caveat, index) in result.text.caveats" :key="index">{{ caveat }}</li>
    </ul>
    <ol v-if="result.citations.length" class="space-y-0.5 border-t border-slate-100 pt-2 text-xs">
      <li v-for="cite in result.citations" :key="cite.ref_code">
        [{{ cite.number }}]
        <RouterLink :to="recordLink(cite)" class="font-mono underline">{{ cite.ref_code }}</RouterLink>
        <span class="text-slate-500"> · {{ cite.label }}</span>
      </li>
    </ol>
    <p class="text-xs text-slate-500">
      <template v-if="result.source === 'ai'">
        AI text ({{ result.model }}), checked against the records. Check before acting.
      </template>
      <template v-else>Standard text built from the records, without AI.</template>
    </p>
  </div>
</template>
