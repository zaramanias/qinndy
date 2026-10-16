import type { Expense } from '../api/expenses'
export const expenseShare = (amount: number, total: number): number | null => {
  const value = total > 0 ? amount / total * 100 : NaN
  return Number.isFinite(value) ? value : null
}
export function expenseAnalytics(expenses: Expense[], month: string) {
  const rows = expenses.filter(e => e.date.startsWith(month + '-'))
  const total = rows.reduce((sum, e) => sum + e.total, 0)
  const groups = new Map<string, number>()
  for (const row of rows) groups.set(row.category, (groups.get(row.category) ?? 0) + row.total)
  const categories = [...groups].map(([category, amount]) => ({ category, total: amount, percentage: expenseShare(amount, total) }))
    .sort((a, b) => b.total - a.total || (a.category < b.category ? -1 : a.category > b.category ? 1 : 0))
  const positives = categories.filter(c => c.total > 0)
  const scale = Math.max(0, ...positives.map(c => c.total))
  const weight = positives.reduce((sum, c) => sum + c.total / scale, 0)
  const segments = total > 0 && Number.isFinite(total) ? positives.map(c => ({ category: c.category, width: (c.total / scale) / weight * 100 })) : []
  const largest = [...rows].sort((a, b) => Math.abs(b.total) - Math.abs(a.total) || a.id - b.id).slice(0, 5)
  return { total, count: rows.length, average: rows.length ? total / rows.length : 0, categories, segments, largest,
    topShare: expenseShare(largest.reduce((sum, e) => sum + e.total, 0), total) }
}
