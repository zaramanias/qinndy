import * as auth from '../../api/auth'
import { ApiError } from '../../api/client'
import { AuthMessage } from './AuthMessage'
import { useEffect, useRef, useState } from 'react'
import { AuthShell } from './AuthShell'
import { AuthField } from './AuthField'
import { codeError, emailError, passwordError } from './validation'
export function VerificationFlow({ registration, onBack, onComplete, demo = false }: { registration: boolean; demo?: boolean; onBack: () => void; onComplete: (email: string, message: string) => void }) {
  const [challenge, setChallenge] = useState<auth.ResetChallenge | null>(null)
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const [failure, setFailure] = useState<{ text: string; variant: 'info' | 'error' } | null>(null)
  const [deadline, setDeadline] = useState(0)
  const [step, setStep] = useState(1)
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [submitted, setSubmitted] = useState(false)
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    if (!deadline) return
    const update = () => setSeconds(Math.max(0, Math.ceil((deadline - Date.now()) / 1000)))
    const timer = window.setInterval(update, 1000)
    return () => window.clearInterval(timer)
  }, [deadline])
  const run = async (action: () => Promise<void>) => {
    if (lock.current) return
    lock.current = true; setBusy(true); setFailure(null)
    try { await action() }
    catch (e) {
      const status = e instanceof ApiError ? e.status : 0
      const text = status === 400 ? 'Код неверен или срок действия истёк. Проверьте код.' : status === 409 ? 'Email уже зарегистрирован.' : status === 503 && registration ? 'Не удалось отправить письмо. Попробуйте позже.' : e instanceof Error ? e.message : 'Не удалось выполнить запрос.'
      setFailure({ text, variant: status >= 400 && status < 500 ? 'error' : 'info' })
    } finally { lock.current = false; setBusy(false) }
  }
  const start = () => run(async () => {
    const normalized = email.trim().toLowerCase()
    const result = demo ? { challenge_id: 'demo', expires_in: 900, resend_after: 60 } : registration ? await auth.startRegistration(normalized) : await auth.startPasswordReset(normalized)
    setChallenge(result); setEmail(normalized); setStep(2); setCode(''); setSubmitted(false)
    if (registration && 'resend_after' in result) {
      const delay = result.resend_after as number
      setSeconds(delay); setDeadline(Date.now() + delay * 1000)
    }
  })
  const errors = { code: codeError(code), name: registration && !name.trim() ? 'Введите имя.' : '', password: passwordError(password), confirmation: password !== confirmation ? 'Пароли не совпадают.' : '' }
  return <AuthShell title={registration ? 'Создать аккаунт' : 'Восстановление пароля'} subtitle={step === 1 ? (registration ? 'Начните с email — отправим код подтверждения.' : 'Укажите email, чтобы восстановить доступ.') : (registration ? 'Подтвердите email и завершите регистрацию.' : 'Введите код и выберите новый пароль.')}>
    <div className="auth-steps" aria-label={`Шаг ${step} из 2`}><span className={step === 1 ? 'current' : ''}>1 · Email</span><span className={step === 2 ? 'current' : ''}>2 · Подтверждение</span></div>
    {step === 2 && <AuthMessage variant="info">{registration ? `Код отправлен на ${email}` : 'Если аккаунт с таким email существует, код отправлен.'}</AuthMessage>}
    {failure && <AuthMessage variant={failure.variant}>{failure.text}</AuthMessage>}
    <form noValidate onSubmit={e => {
      e.preventDefault(); if (lock.current) return; setSubmitted(true)
      if (step === 1) { if (!emailError(email)) void start() }
      else if (!Object.values(errors).some(Boolean) && challenge) void run(async () => {
        if (!demo) {
          if (registration) await auth.verifyRegistration(challenge.challenge_id, code, name.trim(), password)
          else await auth.verifyPasswordReset(challenge.challenge_id, code, password)
        }
        onComplete(email, registration ? 'Аккаунт создан. Теперь войдите.' : 'Пароль изменён. Войдите с новым паролем.')
      })
    }}>
      {step === 1 ? <AuthField disabled={busy} label="Email" type="email" autoComplete="email" value={email} onChange={e => setEmail(e.target.value)} error={submitted ? emailError(email) : ''} /> : <>
        <AuthField disabled={busy} label="Код подтверждения" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={e => setCode(e.target.value)} error={submitted ? errors.code : ''} />
        {registration && <AuthField disabled={busy} label="Имя" autoComplete="name" value={name} onChange={e => setName(e.target.value)} error={submitted ? errors.name : ''} />}
        <AuthField disabled={busy} label={registration ? 'Пароль' : 'Новый пароль'} type="password" autoComplete="new-password" value={password} onChange={e => setPassword(e.target.value)} error={submitted ? errors.password : ''} />
        <AuthField disabled={busy} label="Подтверждение пароля" type="password" autoComplete="new-password" value={confirmation} onChange={e => setConfirmation(e.target.value)} error={submitted ? errors.confirmation : ''} />
      </>}
      <button className="auth-primary" disabled={busy} aria-busy={busy} type="submit">{busy ? (step === 1 ? 'Отправляем код…' : 'Сохраняем…') : step === 1 ? 'Получить код' : registration ? 'Создать аккаунт' : 'Сменить пароль'}</button>
    </form>
    {step === 2 && registration && <div className="auth-resend"><button className="auth-link" disabled={busy || seconds > 0} onClick={() => void start()}>Отправить код ещё раз</button>{seconds > 0 && <p>Повторная отправка через {seconds} сек.</p>}</div>}
    <div className="auth-footer"><button className="auth-link" disabled={busy} onClick={onBack}>{demo ? 'Вернуться ко входу' : 'Назад'}</button></div>
  </AuthShell>
}
