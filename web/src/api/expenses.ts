import { apiFetch, readJson } from './client'
export interface Expense { id: number; date: string; merchant: string; category: string; total: number; filename: string }
export async function getExpenses(): Promise<Expense[]> {
  const response = await apiFetch('/expenses', undefined, true)
  try {
    const data: unknown = await response.json()
    if (!Array.isArray(data) || !data.every(e => e && Number.isInteger(e.id) && typeof e.date === 'string' && typeof e.merchant === 'string' && typeof e.category === 'string' && typeof e.total === 'number' && Number.isFinite(e.total) && typeof e.filename === 'string')) throw new Error()
    return data
  } catch { throw new Error('Сервер вернул некорректный список расходов.') }
}

export type ExpenseChanges = Pick<Expense, 'merchant' | 'category' | 'total' | 'date'>
export async function updateExpense(id: number, changes: ExpenseChanges): Promise<Expense> {
  const { merchant, category, total, date } = changes
  const response = await apiFetch(`/expenses/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ merchant, category, total, date }) }, true)
  const data = await readJson(response)
  if (!Number.isInteger(data.id) || typeof data.merchant !== 'string' || typeof data.category !== 'string' || typeof data.date !== 'string' || typeof data.filename !== 'string' || typeof data.total !== 'number' || !Number.isFinite(data.total)) throw new Error('Сервер вернул некорректный ответ.')
  return data as unknown as Expense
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
  if (!Number.isInteger(data.id) || typeof data.merchant !== 'string' || typeof data.category !== 'string' || typeof data.date !== 'string' || typeof data.filename !== 'string' || typeof data.total !== 'number' || !Number.isFinite(data.total)) throw new Error('Сервер вернул некорректный ответ.')
  return data as unknown as Expense
}
