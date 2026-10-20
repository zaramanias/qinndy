import { LandingPage } from '../pages/LandingPage'
import { CurrencySelection } from './CurrencySelection'
import { RegisterPage } from '../pages/RegisterPage'
import { PasswordResetPage } from '../pages/PasswordResetPage'
import type { AuthView } from '../components/auth/validation'
import { AuthMessage } from '../components/auth/AuthMessage'
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import * as auth from '../api/auth'
import { ApiError } from '../api/client'
import { tokenStore } from './tokenStore'
import { LoginPage } from '../pages/LoginPage'
import { AuthShell } from '../components/auth/AuthShell'

export function Session({ children }: { children: (user: auth.CurrentUser, logout: () => void, busy: boolean, invalidate: () => void, changeCurrency: () => void) => ReactNode }) {
  const [view, setView] = useState<AuthView | 'landing'>('landing')
  const [email, setEmail] = useState('')
  const [message, setMessage] = useState('')
  const complete = (email: string, message: string) => { setEmail(email); setMessage(message); setView('login') }
  const [user, setUser] = useState<auth.CurrentUser | null>(null)
  const [accountToken, setAccountToken] = useState<string | null>(null)
  const [phase, setPhase] = useState<'restore' | 'login' | 'ready' | 'error'>('restore')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [changingCurrency, setChangingCurrency] = useState(false)
  const restore = useCallback(async () => {
    let sessionToken: string | null = null
    setPhase('restore'); setError(''); setChangingCurrency(false); setUser(null); setAccountToken(null)
    try {
      sessionToken = tokenStore.get()
      if (!sessionToken) { setView('landing'); setPhase('login'); return }
      const current = await auth.getMe()
      if (sessionToken !== null && tokenStore.get() !== sessionToken) return
      setAccountToken(sessionToken); setUser(current); setPhase('ready')
    } catch (e) {
      if (sessionToken !== null && tokenStore.get() !== sessionToken) return
      if (e instanceof ApiError && e.status === 401) {
        try { tokenStore.clear(); setView('login'); setPhase('login') } catch { setError('Не удалось очистить сохранённую сессию.'); setPhase('error') }
      } else { setError(e instanceof Error ? e.message : 'Не удалось восстановить сессию.'); setPhase('error') }
    }
  }, [])
  useEffect(() => { let active = true; void Promise.resolve().then(() => { if (active) void restore() }); return () => { active = false } }, [restore])
  useEffect(() => {
    const changed = (event: StorageEvent) => { if (event.key === 'qinndy_access_token' || event.key === null) void restore() }
    window.addEventListener('storage', changed)
    return () => window.removeEventListener('storage', changed)
  }, [restore])
  const signIn = async (email: string, password: string) => {
    const token = await auth.login(email, password)
    try { tokenStore.set(token) } catch { throw new Error('Не удалось сохранить сессию в браузере.') }
    await restore()
  }
  const signOut = async () => {
    if (busy) return
    setBusy(true); setError('')
    try {
      try { await auth.logout() } catch (e) { if (!(e instanceof ApiError && e.status === 401)) throw e }
      tokenStore.clear(); setUser(null); setView('landing'); setMessage(''); setPhase('login')
    } catch (e) { setError(e instanceof ApiError ? e.message : 'Не удалось завершить выход. Сессия сохранена; попробуйте снова.') }
    finally { setBusy(false) }
  }
  const invalidate = () => {
    try { tokenStore.clear(); setUser(null); setView('login'); setMessage(''); setPhase('login') }
    catch { setError('Не удалось очистить сохранённую сессию.'); setPhase('error') }
  }
  const saveCurrency = async (currency: string) => {
    const token = tokenStore.get()
    if (!token || token !== accountToken || !user) {
      void restore()
      throw new Error('Сессия изменилась. Повторите выбор валюты.')
    }
    const updated = await auth.setAccountCurrency(currency)
    if (tokenStore.get() !== token) {
      void restore()
      throw new Error('Сессия изменилась. Повторите выбор валюты.')
    }
    if (updated.id !== user.id || auth.needsCurrencySelection(updated)) throw new Error('Сервер не подтвердил выбор валюты. Попробуйте снова.')
    setUser(updated); setChangingCurrency(false)
  }
  if (phase === 'restore' || phase === 'error') return <AuthShell title="Qinndy" subtitle={phase === 'restore' ? 'Восстанавливаем сессию…' : 'Не удалось подключиться'}>{error && <AuthMessage variant="info">{error}</AuthMessage>}{phase === 'error' && <button className="auth-primary" onClick={() => void restore()}>Повторить</button>}</AuthShell>
  if (phase === 'login') {
    if (view === 'landing') return <LandingPage onLogin={() => { setMessage(''); setView('login') }} onRegister={() => { setMessage(''); setView('register') }} />
    if (view === 'register') return <RegisterPage onBack={() => setView('landing')} onComplete={complete} />
    if (view === 'reset') return <PasswordResetPage onBack={() => setView('login')} onComplete={complete} />
    return <LoginPage onBack={() => setView('landing')} email={email} message={message} onLogin={signIn} navigate={view => { setMessage(''); setView(view) }} />
  }
  if (user && (auth.needsCurrencySelection(user) || changingCurrency)) return <CurrencySelection key={user.id} user={user} onSave={saveCurrency} onLogout={() => void signOut()} busy={busy} authError={error} optional={!auth.needsCurrencySelection(user)} onCancel={() => setChangingCurrency(false)} />
  return <>{user && children(user, () => void signOut(), busy, invalidate, () => { if (user.currency_change_allowed) setChangingCurrency(true) })}{error && <div className="auth-session-notice"><AuthMessage variant="info">{error}<button onClick={() => void signOut()} disabled={busy}>Повторить выход</button><button aria-label="Закрыть" onClick={() => setError('')}>×</button></AuthMessage></div>}</>
}
