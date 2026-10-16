import type { Expense } from '../api/expenses'
import { categoryLabel } from './categoryLabels'
export const money = (value: number) => `€${new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)}`
export const shortDate = (date: string) => {
  const value = new Date(`${date}T00:00:00Z`)
  return Number.isNaN(value.getTime()) ? date : new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'short', timeZone: 'UTC' }).format(value)
}
export function homeData(expenses: Expense[], user: { name: string; email: string }, now = new Date()) {
  const prefix = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-`
  const previous = new Date(now.getFullYear(), now.getMonth() - 1, 1)
  const selected = expenses.filter(e => e.date.startsWith(prefix(now)))
  const sum = (rows: Expense[]) => {
    const value = rows.reduce((total, e) => total + e.total, 0)
    if (!Number.isFinite(value)) throw new Error('Не удалось рассчитать сумму расходов.')
    return value
  }
  const total = sum(selected)
  const groups = new Map<string, Expense[]>()
  for (const e of selected) groups.set(e.category, [...(groups.get(e.category) ?? []), e])
  const top = [...groups].map(([category, rows]) => ({ category, label: categoryLabel(category), total: sum(rows) }))
    .sort((a, b) => b.total - a.total || (a.category < b.category ? -1 : a.category > b.category ? 1 : 0))[0]
  const percentage = top && total > 0 ? top.total / total * 100 : null
  return {
    user, greeting: 'Доброе утро', month: new Intl.DateTimeFormat('ru-RU', { month: 'long' }).format(now),
    total, count: selected.length,
    previous: { total: sum(expenses.filter(e => e.date.startsWith(prefix(previous)))), month: new Intl.DateTimeFormat('ru-RU', { month: 'long', year: 'numeric' }).format(previous) },
    top: top ? { ...top, percentage: percentage !== null && Number.isFinite(percentage) ? percentage : null } : null,
    recent: [...expenses].sort((a, b) => b.date.localeCompare(a.date) || b.id - a.id).slice(0, 5).map(e => ({ ...e, categoryLabel: categoryLabel(e.category) })),
  }
}
export type HomeData = ReturnType<typeof homeData>
