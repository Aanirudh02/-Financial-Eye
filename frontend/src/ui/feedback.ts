import { ref, shallowRef } from 'vue'

// ---------- short messages after an action ----------

export interface Toast {
  id: number
  text: string
}
export const toasts = ref<Toast[]>([])
let nextId = 1

export function toast(text: string) {
  const id = nextId++
  toasts.value.push({ id, text })
  setTimeout(() => dismissToast(id), 5000)
}
export function dismissToast(id: number) {
  toasts.value = toasts.value.filter((t) => t.id !== id)
}

// ---------- "are you sure?" ----------

export interface ConfirmRequest {
  title: string
  text: string
  /** What the button does, e.g. "Delete party". */
  action: string
  /** The button that changes nothing; "Cancel" would be unclear when the action is a cancel. */
  keep?: string
  /** Runs while the dialog stays open, so a refusal is shown where the question was asked. */
  run: () => Promise<unknown>
  /** Shown if `run` fails without a message of its own. */
  fallback: string
}
export const confirmRequest = shallowRef<ConfirmRequest | null>(null)
export const askConfirm = (request: ConfirmRequest) => (confirmRequest.value = request)
