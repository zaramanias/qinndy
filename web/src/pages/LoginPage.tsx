import { ApiError } from '../api/client'
import { AuthMessage, type AuthMessageVariant } from '../components/auth/AuthMessage'
import { useRef, useState } from 'react'
import { AuthShell } from '../components/auth/AuthShell'
import { AuthField } from '../components/auth/AuthField'
import { emailError, type AuthView } from '../components/auth/validation'
export function LoginPage({ email: initialEmail, message, navigate, onLogin, onBack }: { email: string; message: string; onBack?: () => void; onLogin?: (email: string, password: string) => Promise<void>; navigate: (view: AuthView) => void }) {
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const [email, setEmail] = useState(initialEmail)
  const [password, setPassword] = useState('')
  const [submitted, setSubmitted] = useState(false)
  const [variant, setVariant] = useState<AuthMessageVariant>(message ? 'success' : 'info')
  const [notice, setNotice] = useState(message)
  return <AuthShell title="Войти" subtitle="Рады видеть вас снова. Ваши расходы под контролем.">
    {onBack && <button className="auth-link" disabled={busy} type="button" onClick={onBack}>← На главную</button>}
    {notice && <AuthMessage variant={variant}>{notice}</AuthMessage>}
    <form noValidate onSubmit={async e => {
      e.preventDefault(); if (lock.current) return; setSubmitted(true)
      if (emailError(email) || !password) return
      if (!onLogin) { setVariant('info'); setNotice('Форма готова. Вход будет доступен после подключения API.'); return }
      lock.current = true; setBusy(true); setNotice('')
      try { await onLogin(email.trim().toLowerCase(), password) }
      catch (error) { setVariant(error instanceof ApiError && error.status < 500 ? 'error' : 'info'); setNotice(error instanceof Error ? error.message : 'Не удалось войти. Попробуйте снова.') }
      finally { lock.current = false; setBusy(false) }
    }}>
      <AuthField disabled={busy} label="Email" type="email" autoComplete="email" value={email} onChange={e => setEmail(e.target.value)} error={submitted ? emailError(email) : ''} />
      <AuthField disabled={busy} label="Пароль" type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} error={submitted && !password ? 'Введите пароль.' : ''} />
      <button disabled={busy} className="auth-link forgot" type="button" onClick={() => navigate('reset')}>Забыли пароль?</button>
      <button className="auth-primary" disabled={busy} aria-busy={busy} type="submit">{busy ? 'Входим…' : 'Войти'}</button>
    </form>
    <div className="auth-footer">Нет аккаунта? <button disabled={busy} className="auth-link" onClick={() => navigate('register')}>Создать аккаунт</button></div>
  </AuthShell>
}
