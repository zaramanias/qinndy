import { currencyDisplay } from '../auth/currencies'
import { useEffect, useRef, useState } from 'react'
import { createExpense } from '../api/expenses'
import type { Expense } from '../api/expenses'
import { ApiError } from '../api/client'
import { AuthMessage } from '../components/auth/AuthMessage'
import { CategoryBadge } from '../components/CategoryBadge'
import { categoryStyles } from '../data/categoryStyles'
import { categoryLabel } from '../data/categoryLabels'
import './ExpenseDetailPage.css'
import './AddExpensePage.css'
const today = () => {
  const date = new Date()
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}
export function AddExpensePage({ onCancel, onCreated, invalidate, onGuard, currency }: {
  currency: string | null; onCancel: () => void; onCreated: (expense: Expense) => void; invalidate: () => void
  onGuard: (dirty: boolean, busy: boolean) => void
}) {
  const [initialDate] = useState(today)
  const [merchant, setMerchant] = useState('')
  const [category, setCategory] = useState('')
  const [total, setTotal] = useState('')
  const [date, setDate] = useState(initialDate)
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const [message, setMessage] = useState<{ text: string; variant: 'info' | 'error' } | null>(null)
  const dirty = Boolean(merchant || category || total || date !== initialDate)
  useEffect(() => { onGuard(dirty, busy) }, [dirty, busy, onGuard])
  useEffect(() => {
    if (!dirty && !busy) return
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty, busy])
  const submit = async () => {
    if (lock.current) return
    if (!merchant.trim() || !Object.hasOwn(categoryStyles, category) || !total.trim() || !Number.isFinite(Number(total)) || Number(total) < 0.01 || !date) {
      setMessage({ text: `Укажите магазин, категорию, дату и сумму не менее 0,01 ${currencyDisplay(currency)}.`, variant: 'error' }); return
    }
    lock.current = true; setBusy(true); setMessage(null)
    const fields = { merchant: merchant.trim(), category, total: Number(total), date }
    try {
      let expense: Expense
      try { expense = await createExpense(fields) }
      catch (e) {
        if (!(e instanceof ApiError && e.status === 409)) throw e
        if (!window.confirm('Похожий расход уже существует. Всё равно добавить?')) return
        expense = await createExpense(fields, true)
      }
      onCreated(expense)
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) { invalidate(); return }
      setMessage({ text: e instanceof Error ? e.message : 'Не удалось добавить расход.', variant: e instanceof ApiError && e.status < 500 ? 'error' : 'info' })
    } finally { lock.current = false; setBusy(false) }
  }
  return <main className="container expense-detail add-expense">
    <div className="greeting"><h1>Добавить расход</h1></div>
    <div className="card expense-detail-card">
      {message && <AuthMessage variant={message.variant}>{message.text}</AuthMessage>}
      <form onSubmit={e => { e.preventDefault(); void submit() }}>
        <fieldset disabled={busy}>
          <label>Магазин / место<input required value={merchant} onChange={e => setMerchant(e.target.value)} /></label>
          <label>Категория<div className="detail-category"><CategoryBadge category={category} /><select required value={category} onChange={e => setCategory(e.target.value)}>
            <option value="" disabled>Выберите категорию</option>
            {Object.keys(categoryStyles).map(id => <option key={id} value={id}>{categoryLabel(id)}</option>)}
          </select></div></label>
          <div className="detail-fields"><label>Сумма ({currencyDisplay(currency)})<input type="number" min="0.01" step="any" required value={total} onChange={e => setTotal(e.target.value)} /></label>
          <label>Дата<input type="date" required value={date} onChange={e => setDate(e.target.value)} /></label></div>
          <div className="add-expense-actions"><button className="detail-save" type="submit">{busy ? 'Добавляем…' : 'Добавить расход'}</button><button type="button" onClick={onCancel}>Отменить</button></div>
        </fieldset>
      </form>
    </div>
  </main>
}
