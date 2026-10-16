import type { Expense } from '../api/expenses'
export interface ExpenseFilters { search: string; category: string; month: string }
export function filterExpenses(expenses: Expense[], filters: ExpenseFilters) {
  const query = filters.search.trim().toLocaleLowerCase('ru')
  return expenses.filter(e => e.merchant.toLocaleLowerCase('ru').includes(query) && (!filters.category || e.category === filters.category) && (!filters.month || e.date.startsWith(filters.month + '-')))
    .sort((a, b) => b.date.localeCompare(a.date))
}
export const expenseMonths = (expenses: Expense[]) => [...new Set(expenses.map(e => e.date.slice(0, 7)).filter(value => /^\d{4}-(0[1-9]|1[0-2])$/.test(value)))].sort().reverse()
export const monthLabel = (month: string) => new Intl.DateTimeFormat('ru-RU', { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(month + '-01T00:00:00Z'))
