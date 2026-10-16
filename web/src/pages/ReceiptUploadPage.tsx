import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react'
import { cancelReceipt, confirmReceipt, prepareReceipt, uploadError } from '../api/receipts'
import type { PreparedReceipt, ReceiptFields } from '../api/receipts'
import { ApiError } from '../api/client'
import { AuthMessage } from '../components/auth/AuthMessage'
import { Icon } from '../components/Icon'
import { categoryStyles } from '../data/categoryStyles'
import { categoryLabel } from '../data/categoryLabels'
import './ExpenseDetailPage.css'
import './ReceiptUploadPage.css'
export interface ReceiptNavigation { leave: () => Promise<boolean> }
export const ReceiptUploadPage = forwardRef<ReceiptNavigation, { invalidate: () => void; onDone: (message: string) => void; initialPending?: PreparedReceipt; onResolved: (id: string) => void }>(function ReceiptUploadPage({ invalidate, onDone, initialPending, onResolved }, ref) {
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState('')
  const [pending, setPending] = useState<PreparedReceipt | null>(initialPending ?? null)
  const [merchant, setMerchant] = useState(initialPending?.analysis.receipt.merchant ?? '')
  const [category, setCategory] = useState(initialPending?.analysis.receipt.category ?? '')
  const [total, setTotal] = useState(initialPending ? String(initialPending.analysis.receipt.total) : '')
  const [date, setDate] = useState(initialPending?.analysis.receipt.date ?? '')
  const [busy, setBusy] = useState('')
  const lock = useRef(false)
  const sent = useRef<ReceiptFields | null>(null)
  const [frozen, setFrozen] = useState(false)
  const [dragging, setDragging] = useState(false)
  const dragDepth = useRef(0)
  const picker = useRef<HTMLInputElement>(null)
  const [message, setMessage] = useState<{text: string; variant: 'error' | 'info'} | null>(null)
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview) }, [preview])
  const report = (e: unknown, operation: string) => {
    if (e instanceof ApiError && e.status === 401) { invalidate(); return }
    if (e instanceof ApiError && e.status === 404) { if (pending) onResolved(pending.pending_receipt_id); setPending(null); onDone('Черновик больше недоступен.'); return }
    const status = e instanceof ApiError ? e.status : 0
    const text = status === 413 ? 'Файл слишком большой' : status === 415 ? 'Неподдерживаемый формат' : status === 422 ? (operation === 'prepare' ? 'Не удалось распознать чек' : 'Проверьте поля чека.') : status === 409 ? (operation === 'prepare' ? 'Этот файл уже загружен или сохранён.' : 'Черновик занят или уже подтверждён. Повторите попытку с прежними данными.') : status === 400 ? 'Не удалось обработать чек. Проверьте файл.' : e instanceof Error ? e.message : 'Не удалось выполнить запрос.'
    setMessage({ text, variant: status >= 400 && status < 500 ? 'error' : 'info' })
  }
  const run = async (operation: string, action: () => Promise<void>) => {
    if (lock.current) return false
    lock.current = true; setBusy(operation); setMessage(null)
    try { await action(); return true }
    catch (e) { report(e, operation); return false }
    finally { lock.current = false; setBusy('') }
  }
  const cancel = async () => {
    if (!pending) return true
    return run('cancel', async () => { await cancelReceipt(pending.pending_receipt_id); onResolved(pending.pending_receipt_id); setPending(null); sent.current = null; setFrozen(false) })
  }
  useImperativeHandle(ref, () => ({ leave: async () => {
    if (lock.current) return false
    if (!pending) return true
    if (!window.confirm('Отменить черновик чека и уйти?')) return false
    return cancel()
  } }))
  const choose = (files: FileList | null) => {
    if (lock.current || pending || !files?.length) return
    if (files.length !== 1) { setMessage({text:'Выберите один файл.',variant:'error'}); return }
    const error = uploadError(files[0])
    if (error) { setMessage({text:error,variant:'error'}); return }
    setFile(files[0]); setPreview(URL.createObjectURL(files[0])); setMessage(null)
  }
  return <main className="container expense-detail receipt-upload">
    <div className="greeting"><h1>{pending ? 'Проверьте чек' : 'Добавить чек'}</h1><p>{pending ? 'Проверьте распознанные данные перед сохранением' : 'Загрузите фото чека — распознаем данные для вас'}</p></div>
    <div className="card expense-detail-card">
      {message && <AuthMessage variant={message.variant}>{message.text}</AuthMessage>}
      {!pending ? <>
        <div className={dragging ? 'receipt-drop dragging' : 'receipt-drop'}
          onDragOver={e => e.preventDefault()}
          onDragEnter={e => { e.preventDefault(); dragDepth.current++; setDragging(true) }}
          onDragLeave={() => { if (--dragDepth.current <= 0) setDragging(false) }}
          onDrop={e => { e.preventDefault(); dragDepth.current = 0; setDragging(false); choose(e.dataTransfer.files) }}>
          <Icon name="receipt" size={44} /><p>Перетащите фото чека сюда</p>
          <button className="text-action" disabled={Boolean(busy)} onClick={() => picker.current?.click()}>Выбрать файл</button>
          <p>JPG / JPEG, PNG, WEBP · до 20 MB</p>
          <input ref={picker} hidden type="file" accept=".jpg,.jpeg,.png,.webp" onChange={e => { choose(e.target.files); e.target.value = '' }} />
        </div>
        {file && <p className="receipt-filename">{file.name}</p>}
      </> : null}
      {preview && <img className="receipt-preview" src={preview} alt="Предпросмотр выбранного чека" />}
      {!pending ? <button className="detail-save" disabled={!file || Boolean(busy)} onClick={() => {
        if (!file) return
        void run('prepare', async () => {
          const result = await prepareReceipt(file)
          setPending(result); const r = result.analysis.receipt
          setMerchant(r.merchant); setCategory(r.category); setTotal(String(r.total)); setDate(r.date ?? '')
        })
      }}>{busy ? 'Распознаём чек…' : 'Распознать чек'}</button> : <form onSubmit={e => {
        e.preventDefault()
        if (lock.current) return
        if (!sent.current && (!merchant.trim() || !Object.hasOwn(categoryStyles, category) || !total.trim() || !Number.isFinite(Number(total)) || Number(total) <= 0 || !date)) {
          setMessage({text:'Укажите магазин, категорию из списка, положительную сумму и дату.',variant:'error'}); return
        }
        const fields = sent.current ?? { merchant: merchant.trim(), category, total: Number(total), date }
        sent.current = fields; setFrozen(true)
        void run('confirm', async () => {
          try {
            const result = await confirmReceipt(pending.pending_receipt_id, fields)
            onResolved(pending.pending_receipt_id); setPending(null); onDone(result.duplicate_purchase ? 'Чек сохранён. Возможно, такая покупка уже есть.' : 'Чек сохранён.')
          } catch (e) {
            if (e instanceof ApiError && e.status === 422) { sent.current = null; setFrozen(false) }
            throw e
          }
        })
      }}>
        {frozen && <AuthMessage variant="info">Для повторного подтверждения сохраняем прежние данные чека.</AuthMessage>}
        <fieldset disabled={Boolean(busy) || frozen}>
          <label>Магазин<input required value={merchant} onChange={e => setMerchant(e.target.value)} /></label>
          <label>Категория<select value={category} onChange={e => setCategory(e.target.value)}>
            {!Object.hasOwn(categoryStyles, category) && <option value={category}>{category || 'Выберите категорию'}</option>}
            {Object.keys(categoryStyles).map(id => <option key={id} value={id}>{categoryLabel(id)}</option>)}
          </select></label>
          <div className="detail-fields"><label>Сумма<input required type="number" step="any" value={total} onChange={e => setTotal(e.target.value)} /></label>
          <label>Дата<input required type="date" value={date} onChange={e => setDate(e.target.value)} /></label></div>
        </fieldset>
        <div className="receipt-actions"><button className="detail-save" disabled={Boolean(busy)} type="submit">{busy === 'confirm' ? 'Сохраняем…' : 'Подтвердить'}</button>
        <button disabled={Boolean(busy)} type="button" onClick={() => { if (window.confirm('Отменить черновик чека?')) void cancel() }}>{busy === 'cancel' ? 'Отменяем…' : 'Отменить'}</button></div>
      </form>}
    </div>
  </main>
})
