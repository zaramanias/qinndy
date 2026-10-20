import { Icon } from '../components/Icon'
import type { IconName } from '../components/Icon'
import './LandingPage.css'

// Fixed invented presentation data; no account state or API-backed data.
const demoExpenses: { merchant: string; amount: string; category: string; icon: IconName }[] = [
  { merchant: 'Mercado Verde', amount: '47,63 €', category: 'Продукты / Супермаркет', icon: 'groceries' },
  { merchant: 'ALDI', amount: '21,48 €', category: 'Продукты / Супермаркет', icon: 'groceries' },
  { merchant: 'Café Norte', amount: '8,90 €', category: 'Рестораны', icon: 'restaurants' },
  { merchant: 'Metro', amount: '3,20 €', category: 'Транспорт', icon: 'transport' },
]

function DemoSummary() {
  return <div className="landing-preview-summary">
    <span className="landing-mini-label">Расходы за октябрь</span><strong>1 284,30 €</strong>
    <span>27 операций в этом месяце</span><span>Средний расход 47,57 €</span>
    <span className="landing-demo-action">Все операции <Icon name="arrow" size={18} /></span>
  </div>
}

function DemoPrevious() {
  return <div className="landing-white-card landing-previous"><span className="landing-mini-label">Прошлый месяц</span><strong>1 096,40 €</strong><span>сентябрь 2026</span></div>
}

function DemoTopCategory() {
  return <div className="landing-white-card landing-top"><span className="landing-mini-label">Топ категория</span><div className="landing-top-category"><span className="landing-demo-icon"><Icon name="groceries" size={26} /></span><div><strong>412,80 €</strong><span>Продукты / Супермаркет</span></div></div></div>
}

function DemoRecent() {
  return <div className="landing-recent">
    <div className="landing-recent-title"><h3>Последние расходы</h3><span>Все расходы →</span></div>
    <dl className="landing-recent-list">{demoExpenses.map(row => <div key={row.merchant}><dt><span className="landing-demo-icon"><Icon name={row.icon} size={22} /></span><span>{row.merchant}<small>{row.category}</small></span></dt><dd>{row.amount}</dd></div>)}</dl>
  </div>
}

function DemoCategories() {
  return <div className="landing-white-card landing-category-panel"><span className="landing-demo-icon"><Icon name="chart" size={26} /></span><h3>Расходы по категориям</h3><p>Октябрь · EUR</p>
    <dl className="landing-demo-categories"><div><dt>Продукты</dt><dd>412,80 €</dd></div><div><dt>Рестораны</dt><dd>236,50 €</dd></div><div><dt>Транспорт</dt><dd>89,20 €</dd></div></dl>
    <div className="landing-category-bars" aria-hidden="true"><span /><span /><span /></div>
  </div>
}

function DemoAssistant() {
  return <div className="landing-assistant-preview">
    <div className="landing-assistant-heading"><span className="landing-demo-icon"><Icon name="assistant" size={26} /></span><div><h3>qinndy Assistant</h3><span>Ответы по вашим расходам</span></div></div>
    <p className="landing-chat-question"><span>Вы</span>Сколько я потратил в этом месяце?</p>
    <p className="landing-chat-answer"><span>qinndy Assistant</span>В этом месяце вы потратили 1284,30 EUR.</p>
    <p className="landing-assistant-note">По сохранённым расходам · без ручных подсчётов</p>
  </div>
}

function DemoHome() {
  return <div className="landing-phone" aria-label="Пример мобильного Home qinndy с вымышленными расходами Alex">
    <div className="landing-phone-island" aria-hidden="true" />
    <div className="landing-phone-status" aria-hidden="true"><span>18:21</span><span>▮▮▮  ▰</span></div>
    <div className="landing-home-content">
      <div className="landing-phone-header"><img src="/brand/qinndy-logo-primary.png" alt="" /><div><Icon name="bell" size={22} /><span className="landing-avatar">A</span></div></div>
      <div className="landing-phone-greeting">Добрый вечер, Alex <span aria-hidden="true">👋</span></div>
      <p className="landing-phone-subtitle">Вот что происходит с расходами в этом месяце</p>
      <DemoSummary /><DemoPrevious /><DemoTopCategory /><DemoRecent />
    </div>
    <div className="landing-phone-tabs" aria-hidden="true"><span className="active"><Icon name="home" size={22} />Главная</span><span><Icon name="wallet" size={22} />Расходы</span><span><Icon name="chart" size={22} />Статистика</span><span><Icon name="assistant" size={22} />Ассистент</span></div>
  </div>
}

function DemoDashboard() {
  return <div className="landing-browser" aria-label="Пример Web dashboard qinndy с вымышленными данными">
    <div className="landing-browser-chrome" aria-hidden="true"><span>● ● ●</span><span>qinndy · Web</span><span /></div>
    <div className="landing-browser-header"><img src="/brand/qinndy-logo-primary.png" alt="" /><div aria-hidden="true"><span className="active"><Icon name="home" />Главная</span><span><Icon name="wallet" />Расходы</span><span><Icon name="chart" />Статистика</span><span><Icon name="assistant" />Ассистент</span></div><span className="landing-avatar">A</span></div>
    <div className="landing-browser-body"><h3>Добрый вечер, Alex <span aria-hidden="true">👋</span></h3><p>Вот что происходит с расходами в этом месяце</p>
      <div className="landing-dashboard-grid"><DemoSummary /><div className="landing-dashboard-secondary"><DemoPrevious /><DemoTopCategory /></div></div>
      <DemoRecent />
    </div>
  </div>
}

export function LandingPage({ onLogin, onRegister }: { onLogin: () => void; onRegister: () => void }) {
  const actions = <div className="landing-actions"><button className="landing-primary" onClick={onRegister}>Создать аккаунт</button><button className="landing-secondary" onClick={onLogin}>Войти</button></div>
  return <div className="landing-page">
    <header className="landing-header"><div className="container landing-header-inner">
      <img className="landing-logo" src="/brand/qinndy-logo-primary.png" alt="qinndy" />
      <nav className="landing-header-actions" aria-label="Вход в qinndy"><button className="landing-secondary" onClick={onLogin}>Войти</button><button className="landing-primary" onClick={onRegister}>Создать аккаунт</button></nav>
    </div></header>
    <main className="container landing-main">
      <section className="landing-hero" aria-labelledby="landing-title">
        <div className="landing-hero-copy"><p className="landing-eyebrow">УЧЁТ РАСХОДОВ БЕЗ ЛИШНЕГО ШУМА</p>
          <h1 id="landing-title">Понимайте, куда<br />уходят деньги.</h1>
          <p className="landing-intro">qinndy собирает ваши расходы в одном месте — история покупок, статистика и Assistant, которому можно задавать вопросы о своих тратах.</p>
          <p className="landing-slogan" lang="en">Spend with clarity.</p>{actions}
        </div>
        <div className="landing-preview">
          <div className="landing-product-stage"><DemoHome /><div className="landing-hero-detail"><DemoCategories /><p>Покупки, категории и общая картина — в одном аккаунте.</p></div></div>
          <div className="landing-mobile-assistant"><DemoAssistant /></div>
        </div>
      </section>
      <section className="landing-section landing-web-section" aria-labelledby="landing-web-title"><h2 id="landing-web-title">Всё видно с первого взгляда.</h2><p className="landing-section-intro">Ваш финансовый кабинет — на большом экране.</p><DemoDashboard /></section>
      <section className="landing-section landing-story" aria-labelledby="landing-history-title"><div className="landing-story-copy"><h2 id="landing-history-title">Расходы — не просто список.</h2><p>История, категории и статистика помогают увидеть, на что действительно уходят деньги.</p></div><DemoCategories /></section>
      <section className="landing-section landing-story landing-assistant-story" aria-labelledby="landing-assistant-title"><DemoAssistant /><div className="landing-story-copy"><h2 id="landing-assistant-title">Спросите вместо того, чтобы считать вручную.</h2><p>qinndy Assistant отвечает на вопросы по вашим сохранённым расходам обычными словами.</p></div></section>
      <section className="landing-section landing-final" aria-labelledby="landing-cta-title"><h2 id="landing-cta-title">Расходы становятся понятнее, когда они собраны вместе.</h2><p>Начните с одного аккаунта — qinndy сохранит вашу историю и поможет увидеть общую картину.</p>{actions}</section>
    </main>
    <footer className="container landing-footer"><strong>qinndy</strong><span lang="en">Spend with clarity.</span><span>© 2026 qinndy</span></footer>
  </div>
}
