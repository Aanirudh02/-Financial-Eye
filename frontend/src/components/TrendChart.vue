<script setup lang="ts">
/**
 * Two series over months, as grouped columns or lines, with a table view.
 *
 * Colours follow the side of the business, not the rank: customer-side series (sales, money
 * received) are blue, supplier-side series (purchases, money paid) are orange, in every chart.
 * Both colours come from style.css, with their own step for each mode.
 */
import {
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  Legend,
  LinearScale,
  LineElement,
  PointElement,
  Tooltip,
  type ChartOptions,
} from 'chart.js'
import { computed, ref } from 'vue'
import { Bar, Line } from 'vue-chartjs'
import { money, moneyShort } from '../format'
import { isDark } from '../ui/theme'

ChartJS.register(
  BarElement,
  CategoryScale,
  Legend,
  LinearScale,
  LineElement,
  PointElement,
  Tooltip,
)

export interface Series {
  label: string
  side: 'customer' | 'supplier'
  values: number[]
}

const props = defineProps<{
  title: string
  kind: 'bar' | 'line'
  labels: string[]
  series: Series[]
  /** Money flows start the axis at zero; prices may start higher to show small moves. */
  fromZero?: boolean
}>()

/** A canvas cannot use CSS variables, so they are read here, again after each theme change. */
const colours = computed(() => {
  void isDark.value
  const css = getComputedStyle(document.documentElement)
  const read = (name: string) => css.getPropertyValue(name).trim()
  return {
    customer: read('--c-customer'),
    supplier: read('--c-supplier'),
    text: read('--c-muted'),
    ink: read('--c-ink'),
    grid: read('--c-line'),
    surface: read('--c-surface'),
  }
})

const showTable = ref(false)

const data = computed(() => ({
  labels: props.labels,
  datasets: props.series.map((s) => ({
    label: s.label,
    data: s.values,
    backgroundColor: colours.value[s.side],
    borderColor: colours.value[s.side],
    // columns: thin, rounded at the data end only; lines: 2px, markers on hover
    maxBarThickness: 24,
    borderRadius: { topLeft: 4, topRight: 4 },
    borderSkipped: 'bottom' as const,
    borderWidth: props.kind === 'line' ? 2 : 0,
    pointRadius: 0,
    pointHoverRadius: 5,
    pointHoverBorderWidth: 2,
    pointHoverBorderColor: colours.value.surface,
    pointHoverBackgroundColor: colours.value[s.side],
    pointHitRadius: 12,
  })),
}))

// shared by both chart kinds; Chart.js types bar and line options separately
const common = computed(() => ({
  responsive: true,
  maintainAspectRatio: false,
  animation: false as const,
  font: { family: getComputedStyle(document.body).fontFamily },
  interaction: { mode: 'index' as const, intersect: false },
  plugins: {
    legend: {
      position: 'top' as const,
      align: 'start' as const,
      labels: {
        color: colours.value.text,
        usePointStyle: true,
        pointStyle: 'rectRounded' as const,
        boxHeight: 8,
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
      boxPadding: 4,
      usePointStyle: true,
      callbacks: {
        // only the fields both chart kinds share
        label: (item: { dataset: { label?: string }; parsed: { y: number | null } }) =>
          ` ${item.dataset.label}: ${money(item.parsed.y ?? 0)}`,
      },
    },
  },
  scales: {
    x: {
      grid: { display: false },
      ticks: { color: colours.value.text, maxRotation: 0, autoSkipPadding: 12 },
    },
    y: {
      beginAtZero: props.fromZero !== false,
      border: { display: false },
      grid: { color: colours.value.grid },
      ticks: {
        color: colours.value.text,
        maxTicksLimit: 5,
        callback: (value: string | number) => moneyShort(value),
      },
    },
  },
}))
const barOptions = computed<ChartOptions<'bar'>>(() => ({
  ...common.value,
  datasets: { bar: { categoryPercentage: 0.7, barPercentage: 0.85 } },
}))
const lineOptions = computed<ChartOptions<'line'>>(() => common.value)
</script>

<template>
  <figure class="card min-w-0 p-5">
    <figcaption class="flex items-center justify-between gap-3">
      <span class="card-title">{{ title }}</span>
      <button v-if="labels.length" type="button" class="link shrink-0" @click="showTable = !showTable">
        {{ showTable ? 'Show as chart' : 'Show as table' }}
      </button>
    </figcaption>

    <p v-if="labels.length === 0" class="py-24 text-center text-muted">Nothing in this period.</p>
    <div v-else-if="!showTable" class="relative mt-3 h-72 min-w-0">
      <Bar v-if="kind === 'bar'" :data="data" :options="barOptions" :aria-label="title" role="img" />
      <Line v-else :data="data" :options="lineOptions" :aria-label="title" role="img" />
    </div>
    <div v-else class="mt-3 h-72 overflow-y-auto">
      <table class="table table-compact table-flush">
        <thead class="sticky top-0 bg-surface">
          <tr>
            <th>Month</th>
            <th v-for="s in series" :key="s.label" class="num">{{ s.label }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(label, index) in labels" :key="label">
            <td>{{ label }}</td>
            <td v-for="s in series" :key="s.label" class="num">
              {{ money(s.values[index] ?? 0) }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </figure>
</template>
