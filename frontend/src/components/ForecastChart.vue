<script setup lang="ts">
/**
 * One series: the months that happened (solid line), the forecast (dashed line) and the range it
 * is likely to stay inside (a band), with a table view of the same figures.
 *
 * The side of the business sets the colour, as in the other charts: customer side blue, supplier
 * side orange, and the cash balance in the brand colour. The forecast is told apart from the past
 * by its dashes as well as its place, so colour is never the only cue.
 */
import {
  CategoryScale,
  Chart as ChartJS,
  Filler,
  Legend,
  LinearScale,
  LineElement,
  PointElement,
  Tooltip,
  type ChartOptions,
} from 'chart.js'
import { computed, ref } from 'vue'
import { Line } from 'vue-chartjs'
import type { ForecastPoint } from '../api/forecast'
import { money, moneyShort, month } from '../format'
import { isDark } from '../ui/theme'

ChartJS.register(CategoryScale, Filler, Legend, LinearScale, LineElement, PointElement, Tooltip)

const props = defineProps<{
  title: string
  side: 'customer' | 'supplier' | 'brand'
  history: { month: string; actual: string }[]
  points: ForecastPoint[]
  /** Balances can be negative; money flows start at zero. */
  allowNegative?: boolean
}>()

const showTable = ref(false)

const colours = computed(() => {
  void isDark.value
  const css = getComputedStyle(document.documentElement)
  const read = (name: string) => css.getPropertyValue(name).trim()
  return {
    line: read({ customer: '--c-customer', supplier: '--c-supplier', brand: '--c-brand' }[props.side]),
    text: read('--c-muted'),
    ink: read('--c-ink'),
    grid: read('--c-line'),
    surface: read('--c-surface'),
  }
})

/** "#2a78d6" -> "rgba(42, 120, 214, 0.18)": a canvas cannot fade a CSS variable. */
function fade(hex: string, alpha: number): string {
  const value = hex.replace('#', '')
  if (value.length !== 6) return hex
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(value.slice(i, i + 2), 16))
  return `rgba(${r}, ${g}, ${b}, ${alpha})`
}

const HIDDEN = '__range-low'
const labels = computed(() => [
  ...props.history.map((h) => h.month),
  ...props.points.map((p) => p.month),
])
const pad = (count: number) => Array<number | null>(count).fill(null)

const data = computed(() => {
  const past = props.history.length
  const lastActual = past ? Number(props.history[past - 1].actual) : null
  // finished forecast months show what happened, so the line goes on after the forecast starts
  const happened = props.points.map((p) => (p.complete && p.actual !== null ? Number(p.actual) : null))
  const line = colours.value.line
  const base = { pointRadius: 0, pointHoverRadius: 5, pointHitRadius: 12, tension: 0.2 }
  return {
    labels: labels.value.map((m) => month(m)),
    datasets: [
      {
        ...base,
        label: 'What happened',
        data: [...props.history.map((h) => Number(h.actual)), ...happened],
        borderColor: line,
        backgroundColor: line,
        borderWidth: 2,
        spanGaps: false,
      },
      {
        ...base,
        label: HIDDEN,
        data: [...pad(past), ...props.points.map((p) => Number(p.low))],
        borderWidth: 0,
        pointHoverRadius: 0,
        backgroundColor: 'transparent',
        fill: false,
      },
      {
        ...base,
        label: 'Likely range',
        data: [...pad(past), ...props.points.map((p) => Number(p.high))],
        borderWidth: 0,
        pointHoverRadius: 0,
        backgroundColor: fade(line, 0.2),
        fill: '-1',
      },
      {
        ...base,
        label: 'Forecast (estimate)',
        // starts at the last month that happened, so the dashed line joins the solid one
        data: [...pad(Math.max(past - 1, 0)), ...(lastActual === null ? [] : [lastActual]), ...props.points.map((p) => Number(p.predicted))],
        borderColor: line,
        backgroundColor: line,
        borderWidth: 2,
        borderDash: [6, 4],
        pointRadius: 3,
        pointBackgroundColor: colours.value.surface,
        pointBorderColor: line,
        pointBorderWidth: 2,
      },
    ],
  }
})

const options = computed<ChartOptions<'line'>>(() => ({
  responsive: true,
  maintainAspectRatio: false,
  animation: false,
  font: { family: getComputedStyle(document.body).fontFamily },
  interaction: { mode: 'index', intersect: false },
  plugins: {
    legend: {
      position: 'top',
      align: 'start',
      labels: {
        color: colours.value.text,
        usePointStyle: true,
        boxHeight: 8,
        filter: (item) => item.text !== HIDDEN,
      },
    },
    tooltip: {
      backgroundColor: colours.value.surface,
      titleColor: colours.value.ink,
      bodyColor: colours.value.ink,
      borderColor: colours.value.grid,
      borderWidth: 1,
      cornerRadius: 10,
      padding: 12,
      filter: (item) => item.dataset.label !== HIDDEN && item.parsed.y !== null,
      callbacks: {
        label: (item) => ` ${item.dataset.label}: ${money(item.parsed.y ?? 0)}`,
      },
    },
  },
  scales: {
    x: {
      grid: { display: false },
      ticks: { color: colours.value.text, maxRotation: 0, autoSkipPadding: 14 },
    },
    y: {
      beginAtZero: !props.allowNegative,
      border: { display: false },
      grid: { color: colours.value.grid },
      ticks: { color: colours.value.text, maxTicksLimit: 5, callback: (v) => moneyShort(v) },
    },
  },
}))
</script>

<template>
  <figure class="min-w-0">
    <figcaption class="flex items-center justify-between gap-3">
      <span class="font-medium">{{ title }}</span>
      <button type="button" class="link shrink-0" @click="showTable = !showTable">
        {{ showTable ? 'Show as chart' : 'Show as table' }}
      </button>
    </figcaption>

    <div v-if="!showTable" class="relative mt-3 h-72 min-w-0">
      <Line :data="data" :options="options" :aria-label="`${title}: past months and the forecast`" role="img" />
    </div>
    <div v-else class="mt-3 max-h-72 overflow-y-auto">
      <table class="table table-compact table-flush">
        <thead class="sticky top-0 bg-surface">
          <tr>
            <th>Month</th>
            <th class="num">Forecast</th>
            <th class="num">Low</th>
            <th class="num">High</th>
            <th class="num">What happened</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="h in history.slice(-6)" :key="h.month" class="text-muted">
            <td>{{ month(h.month) }}</td>
            <td class="num">—</td>
            <td class="num">—</td>
            <td class="num">—</td>
            <td class="num">{{ money(h.actual) }}</td>
          </tr>
          <tr v-for="point in points" :key="point.month">
            <td>{{ month(point.month) }}</td>
            <td class="num">{{ money(point.predicted) }}</td>
            <td class="num">{{ money(point.low) }}</td>
            <td class="num">{{ money(point.high) }}</td>
            <td class="num">
              <template v-if="point.actual === null">—</template>
              <template v-else>
                {{ money(point.actual) }}
                <span v-if="!point.complete" class="block text-xs text-muted">so far</span>
              </template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </figure>
</template>
