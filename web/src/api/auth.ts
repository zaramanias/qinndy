import { apiFetch, readJson } from './client'
export interface CurrentUser { id: number; name: string | null; email: string }
const invalid = () => new Error('Сервер вернул некорректный ответ.')
export async function login(email: string, password: string): Promise<string> {
  const data = await readJson(await apiFetch('/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email, password }) }))
  if (typeof data.access_token !== 'string' || !data.access_token || data.token_type !== 'bearer' || typeof data.expires_in !== 'number') throw invalid()
  return data.access_token
}
export async function getMe(): Promise<CurrentUser> {
  const data = await readJson(await apiFetch('/auth/me', undefined, true))
  if (!Number.isInteger(data.id) || typeof data.email !== 'string' || !(data.name === null || typeof data.name === 'string')) throw invalid()
  return { id: data.id as number, email: data.email, name: data.name as string | null }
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
