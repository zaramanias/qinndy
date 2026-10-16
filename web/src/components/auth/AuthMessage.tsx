import type { ReactNode } from 'react'
import './AuthMessage.css'
export type AuthMessageVariant = 'info' | 'error' | 'success'
export function AuthMessage({ variant = 'info', children, id, compact = false }: {
  variant?: AuthMessageVariant; children: ReactNode; id?: string; compact?: boolean
}) {
  return <div id={id} role={variant === 'error' ? 'alert' : 'status'} className={`auth-message auth-message--${variant}${compact ? ' auth-message--compact' : ''}`}>{children}</div>
}
