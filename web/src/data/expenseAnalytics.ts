import type { Expense } from '../api/expenses'
import { currencyDisplay } from '../auth/currencies'
export const money = (value: number | null, currency: string | null) => value === null ? '—' :
  `${new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)} ${currencyDisplay(currency)}`

export function currencySummary(rows: Expense[]) {
  const codes = new Set(rows.map(e => e.currency ?? null).filter((c): c is string => c !== null))
  const currency = codes.size === 1 ? [...codes][0] : null
  const known = currency === null ? [] : rows.filter(e => e.currency === currency)
  const unknownCount = rows.filter(e => e.currency == null).length
  const sum = known.reduce((value, e) => value + e.total, 0)
  const total = currency !== null && Number.isFinite(sum) ? sum : null
  const included = total === null ? [] : known
  const mixed = codes.size > 1
  const notes = []
  if (mixed) notes.push('Расходы в разных валютах. Общий денежный итог, категории и рейтинг недоступны.')
  else if (rows.length && currency === null) notes.push('Нет расходов с указанной валютой.')
  else if (currency !== null && total === null) notes.push('Не удалось рассчитать денежный итог.')
  if (unknownCount) notes.push(`Без указанной валюты: ${unknownCount}. Эти расходы не включены в сумму.`)
  return { currency, total, count: rows.length, unknownCount, mixed, included,
    includedCount: included.length, average: total === null ? null : total / included.length, notice: notes.join(' ') }
}

export const expenseShare = (amount: number, total: number | null): number | null => {
  const value = total !== null && total > 0 ? amount / total * 100 : NaN
  return Number.isFinite(value) ? value : null
}
export function expenseAnalytics(expenses: Expense[], month: string) {
  const rows = expenses.filter(e => e.date.startsWith(month + '-'))
  const summary = currencySummary(rows)
  const { total, included } = summary
  const groups = new Map<string, number>()
  for (const row of included) groups.set(row.category, (groups.get(row.category) ?? 0) + row.total)
  const categories = [...groups].map(([category, amount]) => ({ category, total: amount, percentage: expenseShare(amount, total) }))
    .sort((a, b) => b.total - a.total || (a.category < b.category ? -1 : a.category > b.category ? 1 : 0))
  if (categories.some(c => !Number.isFinite(c.total))) return { ...summary, total: null, average: null,
    notice: 'Не удалось рассчитать денежные итоги категорий. ' + summary.notice, categories: [], segments: [], largest: [], topShare: null }
  const positives = categories.filter(c => c.total > 0)
  const scale = Math.max(0, ...positives.map(c => c.total))
  const weight = positives.reduce((sum, c) => sum + c.total / scale, 0)
  const segments = total !== null && total > 0 ? positives.map(c => ({ category: c.category, width: (c.total / scale) / weight * 100 })) : []
  const largest = [...included].sort((a, b) => Math.abs(b.total) - Math.abs(a.total) || a.id - b.id).slice(0, 5)
  return { ...summary, categories, segments, largest,
    topShare: expenseShare(largest.reduce((sum, e) => sum + e.total, 0), total) }
}
