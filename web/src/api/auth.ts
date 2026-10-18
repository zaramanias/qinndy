import { apiFetch, readJson } from './client'
import { currencies } from '../auth/currencies'
export interface CurrentUser {
  id: number; name: string | null; email: string
  primary_currency: string | null
  currency_selection_required: boolean
  currency_change_allowed: boolean
}
const invalid = () => new Error('Сервер вернул некорректный ответ.')
export async function login(email: string, password: string): Promise<string> {
  const data = await readJson(await apiFetch('/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email, password }) }))
  if (typeof data.access_token !== 'string' || !data.access_token || data.token_type !== 'bearer' || typeof data.expires_in !== 'number') throw invalid()
  return data.access_token
}
export function parseCurrentUser(data: Record<string, unknown>): CurrentUser {
  if (!Number.isInteger(data.id) || typeof data.email !== 'string' || !(data.name === null || typeof data.name === 'string') ||
      (data.primary_currency != null && (typeof data.primary_currency !== 'string' || !Object.hasOwn(currencies, data.primary_currency))) ||
      (data.currency_selection_required !== undefined && typeof data.currency_selection_required !== 'boolean') ||
      (data.currency_change_allowed !== undefined && typeof data.currency_change_allowed !== 'boolean')) throw invalid()
  return {
    id: data.id as number, email: data.email, name: data.name as string | null,
    primary_currency: data.primary_currency as string | null ?? null,
    currency_selection_required: data.currency_selection_required as boolean | undefined ?? true,
    currency_change_allowed: data.currency_change_allowed as boolean | undefined ?? false,
  }
}
export const needsCurrencySelection = (user: CurrentUser) => user.primary_currency === null || user.currency_selection_required
export async function getMe(): Promise<CurrentUser> {
  return parseCurrentUser(await readJson(await apiFetch('/auth/me', undefined, true)))
}
export async function setAccountCurrency(currency: string): Promise<CurrentUser> {
  return parseCurrentUser(await readJson(await apiFetch('/account/currency', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ currency }),
  }, true)))
}
export async function logout(): Promise<void> {
  const data = await readJson(await apiFetch('/auth/logout', { method: 'POST' }, true))
  if (data.status !== 'ok') throw invalid()
}

export interface ResetChallenge { challenge_id: string; expires_in: number }
export interface RegistrationChallenge extends ResetChallenge { resend_after: number }
async function postAuth(path: string, body: object) {
  return readJson(await apiFetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }))
}
function challenge(data: Record<string, unknown>): ResetChallenge {
  if (typeof data.challenge_id !== 'string' || !data.challenge_id || !Number.isInteger(data.expires_in) || (data.expires_in as number) <= 0) throw invalid()
  return { challenge_id: data.challenge_id, expires_in: data.expires_in as number }
}
export async function startRegistration(email: string): Promise<RegistrationChallenge> {
  const data = await postAuth('/auth/register/start', { email })
  if (!Number.isInteger(data.resend_after) || (data.resend_after as number) < 0) throw invalid()
  return { ...challenge(data), resend_after: data.resend_after as number }
}
export async function verifyRegistration(challenge_id: string, code: string, name: string, password: string) {
  const data = await postAuth('/auth/register/verify', { challenge_id, code, name, password })
  if (data.status !== 'ok') throw invalid()
}
export async function startPasswordReset(email: string): Promise<ResetChallenge> {
  return challenge(await postAuth('/auth/password-reset/start', { email }))
}
export async function verifyPasswordReset(challenge_id: string, code: string, new_password: string) {
  const data = await postAuth('/auth/password-reset/verify', { challenge_id, code, new_password })
  if (data.status !== 'ok') throw invalid()
}
