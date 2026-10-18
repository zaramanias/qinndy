import { CategoryBadge } from '../components/CategoryBadge'
import { Icon } from '../components/Icon'
import { money, shortDate, type HomeData } from '../data/homeData'
import { AuthMessage } from '../components/auth/AuthMessage'
import './HomePage.css'
export function HomePage({ data, onAction, loading, error, onRetry }: { data: HomeData; onAction: (action: string) => void; loading: boolean; error: string; onRetry: () => void }) {
  return <main className="container home-page">
    <div className="greeting"><h1>{data.greeting}, {data.user.name} <span>👋</span></h1><p>Вот что происходит с расходами в этом месяце</p></div>
    {loading && <div role="status">Загружаем расходы…</div>}
    {error && <AuthMessage variant="info">{error} <button onClick={onRetry}>Повторить</button></AuthMessage>}
    <section aria-busy={loading} className="overview"  aria-label="Обзор расходов">
      <article className="hero"><div className="hero-circle" /><div className="hero-content"><h2>Расходы за {data.month}</h2><div className="hero-amount">{loading || error ? '—' : money(data.total, data.currency)}</div><ul><li>{loading || error ? '—' : data.count} операции</li><li>Средний расход {loading || error ? '—' : money(data.average, data.currency)}</li></ul>{!loading && !error && data.notice && <p role="status">{data.notice}</p>}<button onClick={() => onAction('Все операции')}>Все операции <Icon name="arrow" /></button></div></article>
      <div className="summary-stack">
        <article className="card summary"><h2>Прошлый месяц</h2><strong className="summary-amount">{loading || error ? '—' : money(data.previous.total, data.previous.currency)}</strong><p>{data.previous.month}</p>{!loading && !error && data.previous.notice && <p role="status">{data.previous.notice}</p>}</article>
        <article className="card summary"><h2>Топ категория</h2>{!loading && !error && data.top ? <div className="summary-detail"><CategoryBadge category={data.top.category} /><div><div className="top-amount"><strong className="summary-amount">{money(data.top.total, data.currency)}</strong>{data.top.percentage !== null && <span className="share" aria-label="Доля расходов месяца">{data.top.percentage.toFixed(1).replace('.', ',')}%</span>}</div><p>{data.top.label}</p></div></div> : <p>{loading || error ? '—' : data.count ? 'Денежная категория недоступна' : 'За этот месяц расходов нет'}</p>}</article>
      </div>
    </section>
    <section className="recent"><div className="section-heading"><h2>Последние расходы</h2><button className="text-action" onClick={() => onAction('Все расходы')}>Все расходы <Icon name="arrow" /></button></div>
      <div className="card recent-card"><ul>{data.recent.slice(0, 5).map(expense => <li key={expense.id}><CategoryBadge category={expense.category} /><div className="expense-info"><strong>{expense.merchant}</strong><p>{expense.categoryLabel} · {shortDate(expense.date)}</p></div><strong className="expense-amount">{money(expense.total, expense.currency)}</strong></li>)}</ul>{!loading && !error && data.recent.length === 0 && <p className="home-empty">Расходов пока нет</p>}{data.recent.length > 0 && <button className="show-more" onClick={() => onAction('Показать больше')}>Показать больше <Icon name="down" size={18} /></button>}</div>
    </section>
  </main>
}
