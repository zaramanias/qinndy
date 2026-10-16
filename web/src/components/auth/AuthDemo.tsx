import { useState } from 'react'
import { LoginPage } from '../../pages/LoginPage'
import { RegisterPage } from '../../pages/RegisterPage'
import { PasswordResetPage } from '../../pages/PasswordResetPage'
import type { AuthView } from './validation'
export function AuthDemo() {
  const [view, setView] = useState<AuthView>(() => { const view = new URLSearchParams(window.location.search).get('view'); return view === 'register' || view === 'reset' ? view : 'login' })
  const [email, setEmail] = useState('')
  const [message, setMessage] = useState('')
  const complete = (value: string, notice: string) => { setEmail(value); setMessage(notice); setView('login') }
  if (view === 'register') return <RegisterPage demo onBack={() => setView('login')} onComplete={complete} />
  if (view === 'reset') return <PasswordResetPage demo onBack={() => setView('login')} onComplete={complete} />
  return <LoginPage email={email} message={message} navigate={next => { setMessage(''); setView(next) }} />
}
