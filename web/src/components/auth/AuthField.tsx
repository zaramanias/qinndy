import { AuthMessage } from './AuthMessage'
import { useId, useState } from 'react'
import type { InputHTMLAttributes } from 'react'
export function AuthField({ label, error, type = 'text', ...props }: InputHTMLAttributes<HTMLInputElement> & { label: string; error?: string }) {
  const id = useId()
  const [visible, setVisible] = useState(false)
  return <div className="auth-field"><label htmlFor={id}>{label}</label><div className="auth-input-wrap"><input {...props} id={id} type={type === 'password' && visible ? 'text' : type} aria-invalid={!!error} aria-describedby={error ? `${id}-error` : undefined} />{type === 'password' && <button type="button" className="password-toggle" aria-label={visible ? `Скрыть: ${label}` : `Показать: ${label}`} aria-pressed={visible} onClick={() => setVisible(!visible)}>{visible ? 'Скрыть' : 'Показать'}</button>}</div>{error && <AuthMessage id={`${id}-error`} variant="error" compact>{error}</AuthMessage>}</div>
}
