import { tokenStore } from '../auth/tokenStore'
const configuredBaseUrl = import.meta.env.VITE_API_BASE_URL?.trim()
export const API_BASE_URL = configuredBaseUrl || (import.meta.env.DEV ? 'http://127.0.0.1:8000' : '')
export class ApiError extends Error {
  readonly status: number
  constructor(status: number) {
    super(status === 401 ? 'Неверный email или пароль.' : status === 429 ? 'Слишком много попыток. Попробуйте позже.' : status === 422 ? 'Проверьте введённые данные.' : status >= 500 ? 'Сервер временно недоступен. Попробуйте снова.' : 'Не удалось выполнить запрос.')
    this.status = status
  }
}
export async function apiFetch(path: string, init?: RequestInit, authenticated = false, acceptedStatuses: readonly number[] = []): Promise<Response> {
  if (!API_BASE_URL) throw new Error('Не настроен адрес API.')
  const headers = new Headers(init?.headers)
  if (authenticated) {
    const token = tokenStore.get()
    if (!token) throw new ApiError(401)
    headers.set('Authorization', `Bearer ${token}`)
  }
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL.replace(/\/+$/, '')}/${path.replace(/^\/+/, '')}`, { ...init, headers, signal: init?.signal ?? AbortSignal.timeout(15000) })
  } catch { throw new Error('Не удалось связаться с сервером. Проверьте соединение и повторите попытку.') }
  // Explicit opt-in for typed error envelopes; ordinary consumers still throw.
  if (!response.ok && !acceptedStatuses.includes(response.status)) throw new ApiError(response.status)
  return response
}
export async function readJson(response: Response): Promise<Record<string, unknown>> {
  try {
    const data: unknown = await response.json()
    if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error()
    return data as Record<string, unknown>
  } catch { throw new Error('Сервер вернул некорректный ответ.') }
}
