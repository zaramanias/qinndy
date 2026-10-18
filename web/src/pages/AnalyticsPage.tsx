import { useState } from 'react'
import type { Expense } from '../api/expenses'
import { expenseAnalytics, expenseShare } from '../data/expenseAnalytics'
import { money, shortDate } from '../data/homeData'
import { monthLabel } from '../data/expenseFilters'
import { categoryLabel } from '../data/categoryLabels'
import { categoryStyle } from '../data/categoryStyles'
import { CategoryBadge } from '../components/CategoryBadge'
import { Icon } from '../components/Icon'
import { AuthMessage } from '../components/auth/AuthMessage'
import './AnalyticsPage.css'
const monthKey = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`
const percent = (value: number) => `${value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%`
export function AnalyticsPage({ expenses, loading, error, onRetry }: { expenses: Expense[]; loading: boolean; error: string; onRetry: () => void }) {
  const current = monthKey(new Date())
  const [month, setMonth] = useState(current)
  const [expanded, setExpanded] = useState(false)
  const changeMonth = (delta: number) => {
    const [year, number] = month.split('-').map(Number)
    const next = monthKey(new Date(year, number - 1 + delta, 1))
    if (next > current) return
    setMonth(next); setExpanded(false)
  }
  const data = expenseAnalytics(expenses, month)
  const hero = data.largest[0]
  const heroShare = hero ? expenseShare(hero.total, data.total) : null
  const invalid = (data.total !== null && !Number.isFinite(data.total)) || (data.average !== null && !Number.isFinite(data.average)) || data.categories.some(c => !Number.isFinite(c.total))
  return <main className="container analytics-page">
    <div className="analytics-heading"><div className="greeting"><h1>Статистика</h1><p>Узнайте, куда уходят ваши деньги</p></div>
      <div className="analytics-month"><button aria-label="Предыдущий месяц" onClick={() => changeMonth(-1)}>‹</button><span aria-live="polite">{monthLabel(month)}</span><button aria-label="Следующий месяц" disabled={month >= current} onClick={() => changeMonth(1)}>›</button></div>
    </div>
    {loading ? <AuthMessage variant="info">Загружаем расходы…</AuthMessage> : error ? <AuthMessage variant="info">{error} <button onClick={onRetry}>Повторить</button></AuthMessage> : invalid ? <AuthMessage variant="error">Не удалось рассчитать суммы расходов.</AuthMessage> : <>
      <section className="card analytics-summary" aria-label="Сводка месяца">
        <div><p>Общая сумма</p><strong>{money(data.total, data.currency)}</strong></div>
        <div><p>Количество операций</p><strong>{data.count}</strong></div>
        <div><p>Средний расход</p><strong>{money(data.average, data.currency)}</strong></div>
      </section>
      {data.notice && <AuthMessage variant="info">{data.notice}</AuthMessage>}
      {!data.count ? <p className="analytics-empty">За этот месяц расходов нет</p> : data.total === null ? null : <div className="analytics-columns">
        <section className="card analytics-panel"><h2>Расходы по категориям</h2>
          {data.segments.length > 0 && <div className="analytics-bar" role="img" aria-label="Распределение положительных сумм категорий">
            {data.segments.map(c => <span key={c.category} title={categoryLabel(c.category)} style={{ width: `${c.width}%`, background: categoryStyle(c.category).color }} />)}
          </div>}
          <ul className="analytics-rows">{data.categories.slice(0, expanded ? undefined : 3).map(c => <li key={c.category}>
            <CategoryBadge category={c.category} /><div className="analytics-row-text"><strong>{categoryLabel(c.category)}</strong><p>{money(c.total, data.currency)}</p></div>
            {c.percentage !== null && <span>{percent(c.percentage)}</span>}
          </li>)}</ul>
          {data.categories.length > 3 && <button className="analytics-toggle text-action" aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>{expanded ? 'Свернуть' : `Показать ещё ${data.categories.length - 3}`}<span className={expanded ? 'analytics-chevron expanded' : 'analytics-chevron'}><Icon name="down" size={18} /></span></button>}
        </section>
        <section className="card analytics-panel"><h2>Крупнейшие расходы</h2>
          {hero && <div className="analytics-largest"><p>Самая крупная трата</p><h3>{hero.merchant}</h3><strong className="analytics-hero-amount">{money(hero.total, hero.currency)}</strong>
            <div className="analytics-hero-category"><CategoryBadge category={hero.category} /><p>{categoryLabel(hero.category)} · {shortDate(hero.date)}</p></div>
            {heroShare !== null && <p>{percent(heroShare)} расходов месяца</p>}
          </div>}
          <ul className="analytics-rows">{data.largest.slice(1).map(e => <li key={e.id}><CategoryBadge category={e.category} /><div className="analytics-row-text"><strong>{e.merchant}</strong><p>{categoryLabel(e.category)} · {shortDate(e.date)}</p></div><strong>{money(e.total, e.currency)}</strong></li>)}</ul>
          {data.topShare !== null && <p className="analytics-insight">Топ-{data.largest.length} расходов составили {percent(data.topShare)} расходов месяца</p>}
        </section>
      </div>}
    </>}
  </main>
}
