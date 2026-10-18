import { apiFetch, readJson } from './client'
import { currencies } from '../auth/currencies'
export interface Expense { id: number; date: string; merchant: string; category: string; total: number; filename: string; currency: string | null; currency_source: string | null }
export function parseExpense(value: unknown): Expense {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Сервер вернул некорректный расход.')
  const e = value as Record<string, unknown>
  if (!Number.isInteger(e.id) || typeof e.date !== 'string' || typeof e.merchant !== 'string' ||
      typeof e.category !== 'string' || typeof e.filename !== 'string' || typeof e.total !== 'number' || !Number.isFinite(e.total) ||
      (e.currency != null && (typeof e.currency !== 'string' || !Object.hasOwn(currencies, e.currency))) ||
      (e.currency_source != null && typeof e.currency_source !== 'string')) throw new Error('Сервер вернул некорректный расход.')
  return { id: e.id as number, date: e.date, merchant: e.merchant, category: e.category, total: e.total,
    filename: e.filename, currency: e.currency as string | null ?? null, currency_source: e.currency_source as string | null ?? null }
}
export async function getExpenses(): Promise<Expense[]> {
  const response = await apiFetch('/expenses', undefined, true)
  try {
    const data: unknown = await response.json()
    if (!Array.isArray(data)) throw new Error()
    return data.map(parseExpense)
  } catch { throw new Error('Сервер вернул некорректный список расходов.') }
}

export type ExpenseChanges = Pick<Expense, 'merchant' | 'category' | 'total' | 'date'>
export async function updateExpense(id: number, changes: ExpenseChanges): Promise<Expense> {
  const { merchant, category, total, date } = changes
  const response = await apiFetch(`/expenses/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ merchant, category, total, date }) }, true)
  const data = await readJson(response)
  return parseExpense(data)
}
export async function deleteExpense(id: number) {
  const data = await readJson(await apiFetch(`/expenses/${id}`, { method: 'DELETE' }, true))
  if (!['ok', 'partial'].includes(data.status as string) || typeof data.expense_deleted !== 'boolean' || !(data.file_deleted === null || typeof data.file_deleted === 'boolean')) throw new Error('Сервер вернул некорректный ответ.')
  return data as { status: string; expense_deleted: boolean; file_deleted: boolean | null }
}
export async function getExpenseReceipt(id: number): Promise<Blob> {
  const response = await apiFetch(`/expenses/${id}/receipt`, undefined, true)
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(response.headers.get('Content-Type')?.split(';')[0] ?? '')) throw new Error('Сервер вернул некорректное изображение.')
  return response.blob()
}

export async function createExpense(changes: ExpenseChanges, confirmDuplicate = false): Promise<Expense> {
  const { merchant, category, total, date } = changes
  const data = await readJson(await apiFetch('/expenses', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ merchant, category, total, date, confirm_duplicate: confirmDuplicate }) }, true))
  return parseExpense(data)
}
