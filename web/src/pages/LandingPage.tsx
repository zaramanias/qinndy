import './LandingPage.css'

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
          <h1 id="landing-title">Понимайте, куда уходят деньги.</h1>
          <p className="landing-intro">qinndy собирает расходы в одном месте: история покупок, понятная статистика и ответы на вопросы о ваших тратах.</p>
          <p className="landing-slogan" lang="en">Spend with clarity.</p>{actions}
        </div>
        <section className="landing-preview" aria-labelledby="landing-preview-title">
          <h2 id="landing-preview-title">Расходы в одном взгляде</h2><p className="landing-demo-note">Пример интерфейса · вымышленные данные</p>
          <div className="landing-preview-summary"><span>Октябрь</span><strong>1 284,30 €</strong><span>27 расходов</span></div>
          <div className="landing-preview-columns">
            <section className="landing-card"><h3>Категории</h3><dl><div><dt>Продукты</dt><dd>412,80 €</dd></div><div><dt>Рестораны</dt><dd>236,50 €</dd></div><div><dt>Транспорт</dt><dd>89,20 €</dd></div></dl></section>
            <section className="landing-card"><h3>Последние расходы</h3><dl><div><dt>Mercado Verde</dt><dd>47,63 €</dd></div><div><dt>ALDI</dt><dd>21,48 €</dd></div><div><dt>Café Norte</dt><dd>8,90 €</dd></div></dl></section>
          </div>
          <section className="landing-card landing-assistant-preview" aria-label="Пример ответа qinndy Assistant"><h3>qinndy Assistant</h3><p><strong>Вы:</strong> Сколько я потратил в этом месяце?</p><p><strong>qinndy Assistant:</strong> В этом месяце вы потратили 1284,30 EUR.</p></section>
        </section>
      </section>
      <section className="landing-section" aria-labelledby="landing-steps-title"><h2 id="landing-steps-title">От покупки до понятной картины расходов.</h2>
        <div className="landing-steps">
          <article className="landing-card"><span className="landing-step-number" aria-hidden="true">01</span><h3>Сохраняйте</h3><p>Добавляйте расходы вручную или сохраняйте покупки с телефона.</p></article>
          <article className="landing-card"><span className="landing-step-number" aria-hidden="true">02</span><h3>Смотрите</h3><p>История и категории помогают быстро понять структуру расходов.</p></article>
          <article className="landing-card"><span className="landing-step-number" aria-hidden="true">03</span><h3>Спрашивайте</h3><p>qinndy Assistant отвечает на вопросы по вашим сохранённым расходам.</p></article>
        </div>
      </section>
      <section className="landing-section" aria-labelledby="landing-benefits-title"><h2 id="landing-benefits-title">Всё необходимое для ясной картины.</h2>
        <div className="landing-benefits">
          <article className="landing-card"><h3>История без хаоса</h3><p>Все сохранённые расходы собраны в одном месте.</p></article>
          <article className="landing-card"><h3>Понятная статистика</h3><p>Смотрите категории и динамику без лишних таблиц.</p></article>
          <article className="landing-card"><h3>Вопрос вместо отчёта</h3><p>Спросите qinndy Assistant о своих расходах обычными словами.</p></article>
          <article className="landing-card"><h3>Телефон и Web</h3><p>Сохраняйте покупки с телефона и просматривайте расходы в Web через один аккаунт.</p></article>
        </div>
      </section>
      <section className="landing-section landing-final" aria-labelledby="landing-cta-title"><h2 id="landing-cta-title">Расходы становятся понятнее, когда они собраны вместе.</h2><p>Начните с одного аккаунта — qinndy сохранит вашу историю и поможет увидеть общую картину.</p>{actions}</section>
    </main>
    <footer className="container landing-footer"><strong>qinndy</strong><span lang="en">Spend with clarity.</span><span>© 2026 qinndy</span></footer>
  </div>
}
