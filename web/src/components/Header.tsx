import { useEffect, useRef, useState } from 'react'
import { Icon, type IconName } from './Icon'
import './Header.css'
import { currencyLabel } from '../auth/currencies'
const navigation: { label: string; icon: IconName }[] = [
  { label: 'Главная', icon: 'home' }, { label: 'Расходы', icon: 'wallet' },
  { label: 'Статистика', icon: 'chart' }, { label: 'Загрузить чек', icon: 'receipt' },
]
export function Header({ user, onAction, logoutBusy = false, activePage = 'Главная', currency, currencyChangeAllowed = false }: { user: { name: string; email: string }; currency: string | null; currencyChangeAllowed?: boolean; logoutBusy?: boolean; activePage?: 'Главная' | 'Расходы' | 'Загрузить чек' | 'Статистика'; onAction: (action: string) => void }) {
  const [open, setOpen] = useState(false)
  const profile = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    const outside = (e: PointerEvent) => { if (!profile.current?.contains(e.target as Node)) setOpen(false) }
    const escape = (e: KeyboardEvent) => { if (e.key === 'Escape') { setOpen(false); trigger.current?.focus() } }
    document.addEventListener('pointerdown', outside); document.addEventListener('keydown', escape)
    return () => { document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', escape) }
  }, [open])
  return <header className="site-header"><div className="container header-inner">
    <button className="brand" onClick={() => onAction('Главная')} aria-label="Qinndy — главная"><img src="/brand/qinndy-logo-primary.png" alt="Qinndy" /></button>
    <nav aria-label="Основная навигация">{navigation.map(({ label, icon }) => <button key={label} className={label === activePage ? 'nav-link active' : 'nav-link'} aria-current={label === activePage ? 'page' : undefined} onClick={() => onAction(label)}><Icon name={icon} />{label}</button>)}</nav>
    <div className="header-actions"><button className="bell" aria-label="Уведомления" onClick={() => onAction('Уведомления')}><Icon name="bell" /><i /></button>
      <div className="profile" ref={profile}><button className="avatar" ref={trigger} aria-label="Меню пользователя" aria-expanded={open} aria-controls="profile-dropdown" onClick={() => setOpen(!open)}>{user.name.slice(0, 1).toUpperCase()}</button>
        {open && <div id="profile-dropdown" className="profile-dropdown"><div className="profile-identity"><strong>{user.name}</strong><span>{user.email}</span><span>Основная валюта</span><span>{currencyLabel(currency)}</span></div>{currencyChangeAllowed && <button onClick={() => { setOpen(false); onAction('Изменить валюту') }}>Изменить валюту</button>}{['Настройки', 'Экспорт данных', 'Выйти'].map(action => <button key={action} disabled={action === 'Выйти' && logoutBusy} className={action === 'Выйти' ? 'logout' : ''} onClick={() => { setOpen(false); onAction(action) }}>{action}</button>)}</div>}
      </div>
    </div>
  </div></header>
}
