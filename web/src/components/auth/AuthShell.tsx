import type { ReactNode } from 'react'
import './Auth.css'
export function AuthShell({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  return <main className="auth-shell"><img className="auth-logo" src="/brand/qinndy-logo-primary.png" alt="Qinndy" /><section className="auth-card"><h1>{title}</h1><p className="auth-subtitle">{subtitle}</p>{children}</section>{new URLSearchParams(window.location.search).has('auth-demo') && <p className="auth-demo-note">Демонстрация интерфейса · данные не отправляются</p>}</main>
}
