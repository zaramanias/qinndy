import { useRef, useState } from 'react'
import type { CurrentUser } from '../api/auth'
import { AuthShell } from '../components/auth/AuthShell'
import { AuthMessage } from '../components/auth/AuthMessage'
import { currencies, currencyLabel } from './currencies'

export function CurrencySelection({ user, onSave, onLogout, busy, authError, optional = false, onCancel }: {
  user: CurrentUser; onSave: (currency: string) => Promise<void>; onLogout: () => void
  busy: boolean; authError: string; optional?: boolean; onCancel: () => void
}) {
  const [selected, setSelected] = useState(optional ? user.primary_currency ?? '' : '')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const lock = useRef(false)
  const submit = async () => {
    if (lock.current || !Object.hasOwn(currencies, selected)) return
    lock.current = true; setSaving(true); setError('')
    try { await onSave(selected) }
    catch (e) { setError(e instanceof Error ? e.message : 'Не удалось сохранить валюту. Попробуйте снова.') }
    finally { lock.current = false; setSaving(false) }
  }
  return <AuthShell title="Выберите основную валюту" subtitle="В ней qinndy будет сохранять ваши новые расходы. Старые расходы без указанной валюты не будут автоматически изменены.">
    <form onSubmit={e => { e.preventDefault(); void submit() }} aria-busy={saving}>
      <div className="auth-field"><label htmlFor="account-currency">Основная валюта</label>
        <select id="account-currency" required value={selected} disabled={saving || busy} onChange={e => setSelected(e.target.value)}>
          <option value="" disabled>Выберите валюту</option>
          {Object.keys(currencies).map(code => <option key={code} value={code}>{currencyLabel(code)}</option>)}
        </select>
      </div>
      {(error || authError) && <AuthMessage variant="error">{error || authError}</AuthMessage>}
      {saving && <p role="status">Сохраняем валюту…</p>}
      <button className="auth-primary" disabled={!selected || saving || busy} type="submit">Подтвердить валюту</button>
      {optional && <button className="auth-link" type="button" disabled={saving || busy} onClick={onCancel}>Отмена</button>}
      <button className="auth-link" type="button" disabled={saving || busy} onClick={onLogout}>Выйти</button>
    </form>
  </AuthShell>
}
