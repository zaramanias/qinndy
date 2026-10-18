import { currencySummary } from '../data/expenseAnalytics'
import { useState } from 'react'
import type { Expense } from '../api/expenses'
import { Icon } from '../components/Icon'
import { CategoryBadge } from '../components/CategoryBadge'
import { AuthMessage } from '../components/auth/AuthMessage'
import { categoryStyles } from '../data/categoryStyles'
import { categoryLabel } from '../data/categoryLabels'
import { money, shortDate } from '../data/homeData'
import { expenseMonths, filterExpenses, monthLabel } from '../data/expenseFilters'
import './ExpensesPage.css'

export function ExpensesPage({ expenses, loading, error, onRetry, onOpen, onAdd }: {
  expenses: Expense[]; loading: boolean; error: string; onRetry: () => void; onOpen: (expense: Expense) => void; onAdd: () => void
}) {
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const [month, setMonth] = useState('')
  const filtered = filterExpenses(expenses, { search, category, month })
  const changed = Boolean(search || category || month)
  const reset = () => { setSearch(''); setCategory(''); setMonth('') }
  const summary = currencySummary(filtered)
  return <main className="container expenses-page">
    <div className="expenses-heading"><div className="greeting"><h1>Расходы</h1><p>Все ваши операции в одном месте</p></div><button className="expenses-add" onClick={onAdd}>Добавить расход</button></div>
    <div className="card expense-filters">
      <label>Поиск<input type="search" placeholder="Поиск по магазину" value={search} onChange={e => setSearch(e.target.value)} /></label>
      <label>Категория<span className="expense-select"><select value={category} onChange={e => setCategory(e.target.value)}>
        <option value="">Все категории</option>
        {Object.keys(categoryStyles).map(id => <option key={id} value={id}>{categoryLabel(id)}</option>)}
      </select><Icon name="down" size={16} /></span></label>
      <label>Месяц<span className="expense-select"><select value={month} onChange={e => setMonth(e.target.value)}>
        <option value="">Все месяцы</option>
        {expenseMonths(expenses).map(value => <option key={value} value={value}>{monthLabel(value)}</option>)}
      </select><Icon name="down" size={16} /></span></label>
      <button className="text-action" disabled={!changed} onClick={reset}>Сбросить</button>
    </div>
    {error && <AuthMessage variant="info">{error} <button onClick={onRetry}>Повторить</button></AuthMessage>}
    <section className="card expenses-list" aria-label="Список расходов" aria-busy={loading}>
      {loading ? <div className="expenses-empty" role="status">Загружаем расходы…</div> : !error && <>
        <div className="expenses-results" role="status"><strong>Найдено: {filtered.length}</strong>{changed && <span>{money(summary.total, summary.currency)}</span>}</div>
        {summary.notice && <AuthMessage variant="info">{summary.notice}</AuthMessage>}
        {filtered.length ? <ul>{filtered.map(expense => <li key={expense.id}><button className="expense-open" onClick={() => onOpen(expense)}>
          <CategoryBadge category={expense.category} />
          <div className="expenses-description"><strong>{expense.merchant}</strong><p>{categoryLabel(expense.category)} · {shortDate(expense.date)}</p></div>
          <strong className="expenses-amount">{money(expense.total, expense.currency)}</strong>
        </button></li>)}</ul> : <div className="expenses-empty"><p>{expenses.length ? 'По выбранным фильтрам расходов нет' : 'Пока нет расходов'}</p>{changed && <button className="text-action" onClick={reset}>Сбросить фильтры</button>}</div>}
      </>}
    </section>
  </main>
}
