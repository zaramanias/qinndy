import type { Expense } from '../api/expenses'
import { categoryLabel } from './categoryLabels'
import { expenseAnalytics } from './expenseAnalytics'
export { money } from './expenseAnalytics'
export const shortDate = (date: string) => {
  const value = new Date(`${date}T00:00:00Z`)
  return Number.isNaN(value.getTime()) ? date : new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'short', timeZone: 'UTC' }).format(value)
}
export function homeData(expenses: Expense[], user: { name: string; email: string }, now = new Date()) {
  const key = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`
  const previous = new Date(now.getFullYear(), now.getMonth() - 1, 1)
  const selected = expenseAnalytics(expenses, key(now))
  const prior = expenseAnalytics(expenses, key(previous))
  const top = selected.categories[0]
  return {
    user, greeting: 'Доброе утро', month: new Intl.DateTimeFormat('ru-RU', { month: 'long' }).format(now),
    ...selected,
    previous: { ...prior, month: new Intl.DateTimeFormat('ru-RU', { month: 'long', year: 'numeric' }).format(previous) },
    top: top ? { ...top, label: categoryLabel(top.category) } : null,
    recent: [...expenses].sort((a, b) => b.date.localeCompare(a.date) || b.id - a.id).slice(0, 5).map(e => ({ ...e, categoryLabel: categoryLabel(e.category) })),
  }
}
export type HomeData = ReturnType<typeof homeData>
