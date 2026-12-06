// Small fetch wrapper: base URL, demo-auth header, JSON, readable errors.

export const API_BASE: string = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'
const USER_KEY = 'demoUser'

export function getDemoUser(): string | null {
  try {
    return localStorage.getItem(USER_KEY)
  } catch {
    return null
  }
}

export function setDemoUser(key: string | null): void {
  try {
    if (key) localStorage.setItem(USER_KEY, key)
    else localStorage.removeItem(USER_KEY)
  } catch {
    /* storage unavailable: user just has to log in again */
  }
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function errorFrom(res: Response): Promise<ApiError> {
  let detail = `Request failed (${res.status})`
  try {
    const body = await res.json()
    if (typeof body.detail === 'string') detail = body.detail
    else if (Array.isArray(body.detail)) detail = body.detail.map((d: { msg: string }) => d.msg).join('; ')
  } catch {
    /* not JSON */
  }
  if (res.status === 403) detail = 'Access denied: this page is for administrators only.'
  if (res.status === 429) detail = 'Too many messages - please wait a moment and try again.'
  return new ApiError(res.status, detail)
}

export async function apiRaw(path: string, opts: RequestInit = {}): Promise<Response> {
  const res = await fetch(API_BASE + path, {
    ...opts,
    headers: {
      'Content-Type': 'application/json',
      'X-Demo-User': getDemoUser() ?? '',
      ...(opts.headers ?? {}),
    },
  })
  if (!res.ok) throw await errorFrom(res)
  return res
}

export async function api<T>(path: string, opts: RequestInit = {}): Promise<T> {
  const res = await apiRaw(path, opts)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export function query(params: Record<string, string | number | undefined | null>): string {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') q.set(k, String(v))
  const s = q.toString()
  return s ? `?${s}` : ''
}

export function formatHours(h: number | null): string {
  if (h === null || h === undefined) return '-'
  if (h < 1) return 'less than an hour'
  return h >= 24 ? `${(h / 24).toFixed(1)} days` : `${Math.round(h)} hours`
}

export function money(v: number, currency = 'EUR'): string {
  return new Intl.NumberFormat('en-GB', { style: 'currency', currency, minimumFractionDigits: 2,
    maximumFractionDigits: v < 1 ? 4 : 2 }).format(v)
}
