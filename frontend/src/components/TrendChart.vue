<script setup lang="ts">
/**
 * Two series over months, as grouped columns or lines, with a table view.
 *
 * Colours follow the side of the business, not the rank: customer-side series (sales, money
 * received) are blue, supplier-side series (purchases, money paid) are orange, in every chart.
 * The orange is below 3:1 contrast on white, so the table view is always one click away.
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
}>()

const COLOURS = { customer: '#257de0', supplier: '#f47230' } // palette slots 1 and 2
const TEXT_SECONDARY = '#475569' // slate-600
const GRID = '#e2e8f0' // slate-200

const showTable = ref(false)

const data = computed(() => ({
  labels: props.labels,
  datasets: props.series.map((s) => ({
    label: s.label,
    data: s.values,
    backgroundColor: COLOURS[s.side],
    borderColor: COLOURS[s.side],
    // columns: thin, rounded at the data end only; lines: 2px, markers on hover
    maxBarThickness: 24,
    borderRadius: { topLeft: 4, topRight: 4 },
    borderSkipped: 'bottom' as const,
    borderWidth: props.kind === 'line' ? 2 : 0,
    pointRadius: 0,
    pointHoverRadius: 5,
    pointHitRadius: 12,
  })),
}))

// shared by both chart kinds; Chart.js types bar and line options separately
const common = {
  responsive: true,
  maintainAspectRatio: false,
  animation: false as const,
  interaction: { mode: 'index' as const, intersect: false },
  plugins: {
    legend: {
      position: 'top' as const,
      align: 'start' as const,
      labels: {
        color: TEXT_SECONDARY,
        usePointStyle: true,
        pointStyle: 'rectRounded' as const,
        boxHeight: 8,
      },
    },
    tooltip: {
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
      ticks: { color: TEXT_SECONDARY, maxRotation: 0, autoSkipPadding: 12 },
    },
    y: {
      beginAtZero: true,
      border: { display: false },
      grid: { color: GRID },
      ticks: {
        color: TEXT_SECONDARY,
        maxTicksLimit: 5,
        callback: (value: string | number) => moneyShort(value),
      },
    },
  },
}
const barOptions: ChartOptions<'bar'> = {
  ...common,
  datasets: { bar: { categoryPercentage: 0.7, barPercentage: 0.85 } },
}
const lineOptions: ChartOptions<'line'> = common
</script>

<template>
  <figure class="rounded-lg border border-slate-200 bg-white p-4">
    <figcaption class="flex items-center justify-between">
      <span class="font-medium">{{ title }}</span>
      <button class="text-sm text-slate-600 underline" @click="showTable = !showTable">
        {{ showTable ? 'Show as chart' : 'Show as table' }}
      </button>
    </figcaption>

    <p v-if="labels.length === 0" class="py-16 text-center text-sm text-slate-500">
      Nothing in this period.
    </p>
    <div v-else-if="!showTable" class="mt-2 h-64">
      <Bar v-if="kind === 'bar'" :data="data" :options="barOptions" :aria-label="title" role="img" />
      <Line v-else :data="data" :options="lineOptions" :aria-label="title" role="img" />
    </div>
    <div v-else class="mt-2 max-h-64 overflow-y-auto">
      <table class="w-full text-left text-sm tabular-nums">
        <thead class="sticky top-0 bg-white text-slate-600">
          <tr>
            <th class="py-1 font-medium">Month</th>
            <th v-for="s in series" :key="s.label" class="py-1 text-right font-medium">
              {{ s.label }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(label, index) in labels" :key="label" class="border-t border-slate-100">
            <td class="py-1">{{ label }}</td>
            <td v-for="s in series" :key="s.label" class="py-1 text-right">
              {{ money(s.values[index] ?? 0) }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </figure>
</template>
