<script setup lang="ts">
import { computed } from 'vue'
import { OUTCOME_NAMES, type AlertOutcome } from '../api/alerts'
import { SIGNAL_NAMES } from '../api/detection'
import type { PartyProfile } from '../api/parties'
import { day, money } from '../format'

const props = defineProps<{ profile: PartyProfile }>()

const levelStyles = { high: 'badge-red', medium: 'badge-amber', low: 'badge-neutral' } as const
const isCustomer = computed(() => props.profile.party.party_type === 'customer')
const monthLabel = (month: string) =>
  new Date(`${month}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'short' })
const tallest = computed(() => Math.max(1, ...props.profile.overdue_by_month.map((m) => m.due)))
const anyDue = computed(() => props.profile.overdue_by_month.some((m) => m.due > 0))
const height = (count: number) => `${(count / tallest.value) * 100}%`
const percent = (share: number | null) => (share === null ? '—' : `${Math.round(share * 100)}%`)
const signed = (value: number | null) => (value === null ? '—' : `${value > 0 ? '+' : ''}${value}%`)
const signals = computed(() => Object.entries(props.profile.alerts.by_signal))
const outcomes = computed(() => Object.entries(props.profile.alerts.by_outcome))
</script>

<template>
  <div class="card p-5">
    <div class="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 class="card-title">Profile</h2>
        <p class="text-muted">
          How this {{ profile.party.party_type }} usually behaves, worked out from its own
          invoices and payments (cancelled invoices are left out).
        </p>
      </div>
      <span v-if="profile.is_related_party" class="badge badge-violet" :title="profile.related_note ?? ''">
        Related party<template v-if="profile.related_note"> · {{ profile.related_note }}</template>
      </span>
    </div>

    <p v-if="profile.invoice_count === 0" class="mt-3 text-muted">
      No invoices yet, so there is nothing to describe.
    </p>
    <template v-else>
      <dl class="facts mt-4 grid grid-cols-2 gap-5 sm:grid-cols-4">
        <div>
          <dt class="text-muted">Average invoice</dt>
          <dd class="text-lg font-semibold tabular-nums">{{ money(profile.average_invoice ?? 0) }}</dd>
          <dd class="text-muted">
            median {{ money(profile.median_invoice ?? 0) }}, largest
            {{ money(profile.largest_invoice ?? 0) }}
          </dd>
        </div>
        <div>
          <dt class="text-muted">Settles</dt>
          <dd class="text-lg font-semibold tabular-nums">
            {{
              profile.average_days_late === null
                ? '—'
                : `${profile.average_days_late} days after due`
            }}
          </dd>
          <dd class="text-muted">
            on average, over {{ profile.settled_count }} settled invoices
          </dd>
        </div>
        <div>
          <dt class="text-muted">Paid late</dt>
          <dd class="text-lg font-semibold tabular-nums">{{ percent(profile.share_paid_late) }}</dd>
          <dd class="text-muted">of settled invoices</dd>
        </div>
        <div>
          <dt class="text-muted">Overdue now</dt>
          <dd
            class="text-lg font-semibold tabular-nums"
            :class="profile.open_overdue_count > 0 ? 'text-danger-text' : ''"
          >
            {{ profile.open_overdue_count }}
          </dd>
          <dd class="text-muted">
            active {{ day(profile.first_activity) }} to {{ day(profile.last_activity) }}
          </dd>
        </div>
      </dl>

      <div v-if="anyDue" class="mt-6">
        <h3 class="font-medium text-ink">Late invoices by due month</h3>
        <p class="text-xs text-muted">
          Each column is the invoices that fell due that month; the red part was paid late or is
          still unpaid and past due.
        </p>
        <div class="mt-3 flex h-24 items-end gap-1.5" role="img" :aria-label="`Invoices due and late in each of the last 12 months`">
          <div
            v-for="m in profile.overdue_by_month"
            :key="m.month"
            class="relative flex h-full flex-1 items-end rounded-t bg-subtle"
            :title="`${m.month}: ${m.due} due, ${m.late} late${m.average_days_late ? `, paid ${m.average_days_late} days late on average` : ''}`"
          >
            <div class="absolute inset-x-0 bottom-0 rounded-t bg-line-strong" :style="{ height: height(m.due) }" />
            <div class="absolute inset-x-0 bottom-0 rounded-t bg-danger" :style="{ height: height(m.late) }" />
          </div>
        </div>
        <div class="mt-1 flex gap-1.5 text-center text-[11px] text-muted">
          <span v-for="m in profile.overdue_by_month" :key="m.month" class="flex-1">
            {{ monthLabel(m.month) }}
          </span>
        </div>
      </div>

      <div v-if="!isCustomer && profile.items.length" class="mt-6">
        <h3 class="font-medium text-ink">Prices by item</h3>
        <p class="text-xs text-muted">
          The latest price against the first, and against what other suppliers charged for the same
          item in the 180 days before it (shown when at least two others sold it).
        </p>
        <div class="table-wrap mt-2">
          <table class="table table-flush table-compact">
            <thead>
              <tr>
                <th>Item</th>
                <th class="num">Lines</th>
                <th class="num">First</th>
                <th class="num">Latest</th>
                <th class="num">Change</th>
                <th class="num">Others' median</th>
                <th class="num">Against others</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in profile.items" :key="row.item">
                <td>{{ row.item }}</td>
                <td class="num">{{ row.lines }}</td>
                <td class="num">{{ money(row.first_price) }}</td>
                <td class="num">{{ money(row.latest_price) }}</td>
                <td class="num">{{ signed(row.change_pct) }}</td>
                <td class="num">
                  {{ row.others_median_price ? money(row.others_median_price) : '—' }}
                </td>
                <td
                  class="num"
                  :class="(row.versus_others_pct ?? 0) > 25 ? 'font-medium text-danger-text' : ''"
                >
                  {{ signed(row.versus_others_pct) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>

    <div class="mt-6">
      <h3 class="font-medium text-ink">Flags</h3>
      <p v-if="profile.alerts.total === 0" class="text-muted">
        Detection has not flagged anything for this party.
      </p>
      <template v-else>
        <div class="mt-1 flex flex-wrap items-center gap-2">
          <span class="text-muted">
            {{ profile.alerts.active }} flagged now ({{ profile.alerts.total }} in all)
          </span>
          <template v-for="level in ['high', 'medium', 'low'] as const" :key="level">
            <span
              v-if="profile.alerts.by_level[level]"
              class="badge capitalize tabular-nums"
              :class="levelStyles[level]"
            >
              {{ profile.alerts.by_level[level] }} {{ level }}
            </span>
          </template>
        </div>
        <ul v-if="signals.length" class="mt-2 grid gap-x-6 gap-y-1 sm:grid-cols-2">
          <li v-for="[code, count] in signals" :key="code" class="flex justify-between gap-3">
            <span>{{ SIGNAL_NAMES[code] ?? code }}</span>
            <span class="tabular-nums text-muted">{{ count }}</span>
          </li>
        </ul>
        <p v-if="outcomes.length || profile.alerts.false_alarms" class="mt-2 text-muted">
          Closed cases:
          <template v-for="([outcome, count], i) in outcomes" :key="outcome">
            {{ i ? ', ' : '' }}{{ count }} {{ OUTCOME_NAMES[outcome as AlertOutcome] ?? outcome }}
          </template>
          <template v-if="profile.alerts.false_alarms">
            {{ outcomes.length ? ', ' : '' }}{{ profile.alerts.false_alarms }} false
            {{ profile.alerts.false_alarms === 1 ? 'alarm' : 'alarms' }}
          </template>
        </p>
      </template>
    </div>
  </div>
</template>
