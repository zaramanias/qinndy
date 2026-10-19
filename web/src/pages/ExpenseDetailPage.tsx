import { currencyDisplay } from '../auth/currencies'
import { useEffect, useRef, useState } from 'react'
import { deleteExpense, getExpenseReceipt, updateExpense } from '../api/expenses'
import type { Expense } from '../api/expenses'
import { ApiError } from '../api/client'
import { AuthMessage } from '../components/auth/AuthMessage'
import { CategoryBadge } from '../components/CategoryBadge'
import { categoryStyles } from '../data/categoryStyles'
import { categoryLabel } from '../data/categoryLabels'
import './ExpenseDetailPage.css'

export function ExpenseDetailPage({ expense, onBack, onSaved, onRemoved, invalidate, onGuard }: {
  expense: Expense; onBack: () => void; onSaved: (expense: Expense) => void
  onRemoved: (message: string) => void; invalidate: () => void
  onGuard: (dirty: boolean, busy: boolean) => void
}) {
  const [merchant, setMerchant] = useState(expense.merchant)
  const [category, setCategory] = useState(expense.category)
  const [total, setTotal] = useState(String(expense.total))
  const [date, setDate] = useState(expense.date)
  const [busy, setBusy] = useState('')
  const lock = useRef(false)
  const [message, setMessage] = useState<{ text: string; variant: 'info' | 'error' | 'success' } | null>(null)
  const [image, setImage] = useState('')
  const [receiptMessage, setReceiptMessage] = useState('')
  const dirty = merchant !== expense.merchant || category !== expense.category || total !== String(expense.total) || date !== expense.date
  useEffect(() => { onGuard(dirty, Boolean(busy)) }, [dirty, busy, onGuard])
  useEffect(() => () => { if (image) URL.revokeObjectURL(image) }, [image])
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])

  const run = async (operation: string, action: () => Promise<void>) => {
    if (lock.current) return
    lock.current = true; setBusy(operation); setMessage(null)
    try { await action() }
    catch (e) {
      if (!alive.current) return
      if (e instanceof ApiError && e.status === 401) { invalidate(); return }
      if (e instanceof ApiError && e.status === 404) { onRemoved('Расход уже недоступен.'); return }
      const text = e instanceof ApiError && e.status === 409 ? 'Расход изменился. Вернитесь к списку, обновите данные и попробуйте снова.' : e instanceof Error ? e.message : 'Не удалось выполнить запрос.'
      setMessage({ text, variant: e instanceof ApiError && e.status < 500 ? 'error' : 'info' })
    } finally { lock.current = false; if (alive.current) setBusy('') }
  }
  const save = () => {
    if (!merchant.trim() || !category.trim() || !total.trim() || !Number.isFinite(Number(total)) || !date) {
      setMessage({ text: 'Проверьте магазин, категорию, сумму и дату.', variant: 'error' }); return
    }
    void run('save', async () => {
      const result = await updateExpense(expense.id, { merchant: merchant.trim(), category, total: Number(total), date })
      if (!alive.current) return
      setMerchant(result.merchant); setCategory(result.category); setTotal(String(result.total)); setDate(result.date)
      onSaved(result); setMessage({ text: 'Изменения сохранены.', variant: 'success' })
    })
  }
  const receipt = () => {
    if (image) { setImage(''); return }
    setReceiptMessage('')
    void run('receipt', async () => {
      try {
        const blob = await getExpenseReceipt(expense.id)
        if (alive.current) setImage(URL.createObjectURL(blob))
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) { setReceiptMessage('Изображение чека недоступно'); return }
        throw e
      }
    })
  }
  return <main className="container expense-detail">
    <button className="text-action" disabled={Boolean(busy)} onClick={onBack}>← Назад к расходам</button>
    <div className="greeting"><h1>Изменить расход</h1></div>
    <div className="card expense-detail-card">
      {message && <AuthMessage variant={message.variant}>{message.text}</AuthMessage>}
      <form onSubmit={e => { e.preventDefault(); save() }}>
        <fieldset disabled={Boolean(busy)}>
          <label>Магазин / место<input value={merchant} onChange={e => setMerchant(e.target.value)} required /></label>
          <label>Категория<div className="detail-category"><CategoryBadge category={category} /><select value={category} onChange={e => setCategory(e.target.value)}>
            {!Object.hasOwn(categoryStyles, expense.category) && <option value={expense.category}>{categoryLabel(expense.category)}</option>}
            {Object.keys(categoryStyles).map(id => <option key={id} value={id}>{categoryLabel(id)}</option>)}
          </select></div></label>
          <div className="detail-fields"><label>Сумма ({currencyDisplay(expense.currency)})<input type="number" step="any" required value={total} onChange={e => setTotal(e.target.value)} /></label>
          <label>Дата<input type="date" required value={date} onChange={e => setDate(e.target.value)} /></label></div>
          <button className="detail-save" disabled={!dirty} type="submit">{busy === 'save' ? 'Сохраняем…' : 'Сохранить'}</button>
        </fieldset>
      </form>
      {expense.filename && !expense.filename.startsWith('manual ') && <section className="detail-receipt"><h2>Чек</h2>
        <button className="text-action" disabled={Boolean(busy)} onClick={receipt}>{busy === 'receipt' ? 'Загружаем…' : image ? 'Скрыть чек' : 'Показать чек'}</button>
        {receiptMessage && <AuthMessage variant="info">{receiptMessage}</AuthMessage>}
        {image && <img src={image} alt="Чек расхода" />}
      </section>}
      <div className="detail-danger"><button disabled={Boolean(busy)} onClick={() => {
        if (lock.current || !window.confirm('Удалить этот расход? Это действие нельзя отменить.')) return
        void run('delete', async () => {
          const result = await deleteExpense(expense.id)
          if (!result.expense_deleted) throw new Error('Удаление не подтверждено. Обновите список расходов.')
          onRemoved(result.file_deleted === false ? 'Расход удалён, но файл чека не удалось очистить.' : 'Расход удалён.')
        })
      }}>{busy === 'delete' ? 'Удаляем…' : 'Удалить расход'}</button></div>
    </div>
  </main>
}
