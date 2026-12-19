const rupees = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' })
const wholeRupees = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
})
const compactRupees = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  notation: 'compact',
  maximumFractionDigits: 1,
})
const longDate = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
const monthName = new Intl.DateTimeFormat('en-IN', { month: 'short', year: '2-digit' })

/** "12500.00" -> "₹12,500.00" */
export const money = (value: string | number) => rupees.format(Number(value))

/** "12500.40" -> "₹12,500", for headline figures; keep the exact amount one hover away */
export const moneyWhole = (value: string | number) => wholeRupees.format(Number(value))

/** "1250000.00" -> "₹12.5L", for chart axes and tight spaces */
export const moneyShort = (value: string | number) => compactRupees.format(Number(value))

// dates arrive as "2026-03-01"; parse as local dates so the day does not shift
const parseDay = (day: string) => {
  const [year, month, date] = day.split('-').map(Number)
  return new Date(year, month - 1, date ?? 1)
}

/** "2026-03-01" -> "1 Mar 2026" */
export const day = (value: string | null) => (value ? longDate.format(parseDay(value)) : '—')

/** "2026-03" -> "Mar 26" */
export const month = (value: string) => monthName.format(parseDay(value))

const dateTime = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' })

/** "2026-03-01T09:30:00Z" -> "1 Mar 2026, 3:00 pm", in the browser's time zone */
export const when = (value: string) => dateTime.format(new Date(value))

/** Today as "2026-03-01" in the browser's time zone. */
export function isoToday(): string {
  const now = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

export function addDays(dayText: string, days: number): string {
  const date = parseDay(dayText)
  date.setDate(date.getDate() + days)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}
