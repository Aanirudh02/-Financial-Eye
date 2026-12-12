const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000/api/v1'
const TOKEN_KEY = 'financial-eye.token'
const COMPANY_KEY = 'financial-eye.company'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// sessionStorage: the token is gone when the tab closes (see docs/ARCHITECTURE.md, section 5)
export const tokenStore = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (token: string) => sessionStorage.setItem(TOKEN_KEY, token),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
}

/** The company requests work in, sent as X-Company-Id. Kept per tab, like the token. */
export const companyStore = {
  get: () => sessionStorage.getItem(COMPANY_KEY),
  set: (id: number) => sessionStorage.setItem(COMPANY_KEY, String(id)),
  clear: () => sessionStorage.removeItem(COMPANY_KEY),
}

let onUnauthorized: () => void = () => {}

/** Called when a signed-in request is refused, e.g. because the token expired. */
export function setUnauthorizedHandler(handler: () => void) {
  onUnauthorized = handler
}

interface FieldProblem {
  loc?: (string | number)[]
  msg?: string
}

/** FastAPI sends a string, or for invalid input a list of field problems. */
function describeDetail(detail: unknown): string | null {
  if (typeof detail === 'string') return detail
  if (!Array.isArray(detail)) return null
  return detail
    .map((problem: FieldProblem) => {
      const field = (problem.loc ?? []).filter((part) => part !== 'body').join(' › ')
      const message = (problem.msg ?? 'is invalid').replace(/^Value error, /, '')
      return field ? `${field}: ${message}` : message
    })
    .join('; ')
}

async function send(method: string, path: string, body?: unknown): Promise<Response> {
  const headers: Record<string, string> = {}
  const token = tokenStore.get()
  if (token) headers.Authorization = `Bearer ${token}`
  const company = companyStore.get()
  if (company) headers['X-Company-Id'] = company
  const isForm = body instanceof FormData
  // FormData sets its own multipart Content-Type with the boundary
  if (body !== undefined && !isForm) headers['Content-Type'] = 'application/json'

  let response: Response
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'Cannot reach the server')
  }

  if (!response.ok) {
    if (response.status === 401 && token) {
      tokenStore.clear()
      onUnauthorized()
    }
    const detail = await response
      .json()
      .then((data) => describeDetail(data?.detail))
      .catch(() => null)
    throw new ApiError(response.status, detail ?? `Request failed with status ${response.status}`)
  }
  return response
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  return (await (await send(method, path, body)).json()) as T
}

type QueryValue = string | number | undefined | null
type Query = Record<string, QueryValue | QueryValue[]>

function withQuery(path: string, query?: Query): string {
  if (!query) return path
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    for (const item of Array.isArray(value) ? value : [value]) {
      if (item !== undefined && item !== null && item !== '') params.append(key, String(item))
    }
  }
  const text = params.toString()
  return text ? `${path}?${text}` : path
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export const apiGet = <T>(path: string, query?: Query) => request<T>('GET', withQuery(path, query))
export const apiPost = <T>(path: string, body: unknown) => request<T>('POST', path, body)
export const apiPatch = <T>(path: string, body: unknown) => request<T>('PATCH', path, body)
export const apiPut = <T>(path: string, body: unknown) => request<T>('PUT', path, body)
export const apiDelete = async (path: string) => {
  await send('DELETE', path)
}
export const apiUpload = <T>(path: string, form: FormData) => request<T>('POST', path, form)

/** Downloads a file that needs the sign-in token, under the server's file name. */
export async function apiDownload(path: string, query?: Query): Promise<void> {
  const response = await send('GET', withQuery(path, query))
  const disposition = response.headers.get('Content-Disposition') ?? ''
  // filename* carries the exact name (any script); filename="" is the plain-ASCII fallback
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition)?.[1]
  const plain = /filename="([^"]+)"/.exec(disposition)?.[1]
  const name = (encoded ? decodeURIComponent(encoded) : plain) ?? 'download'
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
}
