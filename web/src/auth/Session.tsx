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

export function Session({ children }: { children: (user: auth.CurrentUser, logout: () => void, busy: boolean, invalidate: () => void) => ReactNode }) {
  const [view, setView] = useState<AuthView>('login')
  const [email, setEmail] = useState('')
  const [message, setMessage] = useState('')
  const complete = (email: string, message: string) => { setEmail(email); setMessage(message); setView('login') }
  const [user, setUser] = useState<auth.CurrentUser | null>(null)
  const [phase, setPhase] = useState<'restore' | 'login' | 'ready' | 'error'>('restore')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const restore = useCallback(async () => {
    setPhase('restore'); setError('')
    try {
      if (!tokenStore.get()) { setPhase('login'); return }
      setUser(await auth.getMe()); setPhase('ready')
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        try { tokenStore.clear(); setPhase('login') } catch { setError('Не удалось очистить сохранённую сессию.'); setPhase('error') }
      } else { setError(e instanceof Error ? e.message : 'Не удалось восстановить сессию.'); setPhase('error') }
    }
  }, [])
  useEffect(() => { let active = true; void Promise.resolve().then(() => { if (active) void restore() }); return () => { active = false } }, [restore])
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
      tokenStore.clear(); setUser(null); setPhase('login')
    } catch (e) { setError(e instanceof ApiError ? e.message : 'Не удалось завершить выход. Сессия сохранена; попробуйте снова.') }
    finally { setBusy(false) }
  }
  const invalidate = () => {
    try { tokenStore.clear(); setUser(null); setView('login'); setMessage(''); setPhase('login') }
    catch { setError('Не удалось очистить сохранённую сессию.'); setPhase('error') }
  }
  if (phase === 'restore' || phase === 'error') return <AuthShell title="Qinndy" subtitle={phase === 'restore' ? 'Восстанавливаем сессию…' : 'Не удалось подключиться'}>{error && <AuthMessage variant="info">{error}</AuthMessage>}{phase === 'error' && <button className="auth-primary" onClick={() => void restore()}>Повторить</button>}</AuthShell>
  if (phase === 'login') {
    if (view === 'register') return <RegisterPage onBack={() => setView('login')} onComplete={complete} />
    if (view === 'reset') return <PasswordResetPage onBack={() => setView('login')} onComplete={complete} />
    return <LoginPage email={email} message={message} onLogin={signIn} navigate={view => { setMessage(''); setView(view) }} />
  }
  return <>{user && children(user, () => void signOut(), busy, invalidate)}{error && <div className="auth-session-notice"><AuthMessage variant="info">{error}<button onClick={() => void signOut()} disabled={busy}>Повторить выход</button><button aria-label="Закрыть" onClick={() => setError('')}>×</button></AuthMessage></div>}</>
}
