import { AddExpensePage } from './pages/AddExpensePage'
import { AnalyticsPage } from './pages/AnalyticsPage'
import { getPendingReceipts } from './api/receipts'
import type { PreparedReceipt } from './api/receipts'
import { AuthMessage } from './components/auth/AuthMessage'
import { AppShell } from './components/AppShell'
import { ReceiptUploadPage } from './pages/ReceiptUploadPage'
import type { ReceiptNavigation } from './pages/ReceiptUploadPage'
import { Session } from './auth/Session'
import type { CurrentUser } from './api/auth'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Header } from './components/Header'
import { ExpenseDetailPage } from './pages/ExpenseDetailPage'
import { ExpensesPage } from './pages/ExpensesPage'
import { HomePage } from './pages/HomePage'
import { homeData, money } from './data/homeData'
import { getExpenses } from './api/expenses'
import type { Expense } from './api/expenses'
import { ApiError } from './api/client'
function AuthenticatedHome({ user, logout, busy, invalidate, changeCurrency }: { user: CurrentUser; logout: () => void; busy: boolean; invalidate: () => void; changeCurrency: () => void }) {
  const [pendingReceipts, setPendingReceipts] = useState<PreparedReceipt[]>([])
  const [restored, setRestored] = useState<PreparedReceipt | undefined>()
  const [pendingError, setPendingError] = useState('')
  const [pendingAttempt, setPendingAttempt] = useState(0)
  const interacted = useRef(false)
  const receiptFlow = useRef<ReceiptNavigation>(null)
  const [adding, setAdding] = useState(false)
  const [selected, setSelected] = useState<Expense | null>(null)
  const [guard, setGuard] = useState({ dirty: false, busy: false })
  const onGuard = useCallback((dirty: boolean, busy: boolean) => setGuard({ dirty, busy }), [])
  const leaveDetail = () => {
    if (guard.busy || (guard.dirty && !window.confirm('Есть несохранённые изменения. Уйти без сохранения?'))) return false
    setSelected(null); setAdding(false); setGuard({ dirty: false, busy: false }); return true
  }
  const [page, setPage] = useState<'Главная' | 'Расходы' | 'Загрузить чек' | 'Статистика'>('Главная')
  const [expenses, setExpenses] = useState<Expense[]>([])
  const [state, setState] = useState<'loading' | 'ready' | 'error' | 'unauthorized'>('loading')
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let active = true
    void getExpenses().then(rows => {
      homeData(rows, { name: '', email: '' })
      if (active) { setExpenses(rows); setState('ready') }
    }).catch(e => {
      if (!active) return
      if (e instanceof ApiError && e.status === 401) setState('unauthorized')
      else { setError(e instanceof Error ? e.message : 'Не удалось загрузить расходы.'); setState('error') }
    })
    return () => { active = false }
  }, [attempt, user.id])
  useEffect(() => {
    let active = true
    void getPendingReceipts().then(rows => {
      if (!active) return
      setPendingReceipts(rows); setPendingError('')
      if (rows.length === 1 && !interacted.current) {
        setRestored(rows[0]); setPage('Загрузить чек')
      }
    }).catch(e => {
      if (!active) return
      if (e instanceof ApiError && e.status === 401) setState('unauthorized')
      else setPendingError('Не удалось загрузить незавершённые чеки.')
    })
    return () => { active = false }
  }, [user.id, pendingAttempt])
  const resolved = (id: string) => setPendingReceipts(rows => rows.filter(row => row.pending_receipt_id !== id))
  const openPending = (receipt: PreparedReceipt) => {
    if ((selected || adding) && !leaveDetail()) return
    interacted.current = true; setRestored(receipt); setPage('Загрузить чек')
  }
  useEffect(() => { if (state === 'unauthorized') invalidate() }, [state, invalidate])
  const retry = () => { setState('loading'); setError(''); setAttempt(value => value + 1) }
  const [notice, setNotice] = useState('')
  const onAction = async (action: string) => {
    interacted.current = true
    if (page === 'Загрузить чек' && ['Выйти', 'Изменить валюту', 'Главная', 'Расходы', 'Статистика'].includes(action) && !(await receiptFlow.current?.leave())) return
    if ((selected || adding) && ['Выйти', 'Изменить валюту', 'Главная', 'Расходы', 'Загрузить чек', 'Статистика'].includes(action) && !leaveDetail()) return
    if (action === 'Изменить валюту') { changeCurrency(); return }
    if (action === 'Выйти') { logout(); return }
    if (action === 'Загрузить чек') { if (page !== 'Загрузить чек') setRestored(undefined); setPage('Загрузить чек'); setNotice(''); return }
    if (action === 'Статистика') { setPage('Статистика'); setNotice(''); return }
    if (action === 'Главная') { setPage('Главная'); setNotice(''); return }
    if (['Расходы', 'Все расходы', 'Все операции', 'Показать больше'].includes(action)) { setPage('Расходы'); setNotice(''); return }
    setNotice(`${action}: скоро появится`)
  }
  const data = homeData(expenses, { name: user.name?.trim() || user.email, email: user.email })
  const removed = (message: string) => {
    setExpenses(rows => rows.filter(row => row.id !== selected?.id))
    setSelected(null); setGuard({ dirty: false, busy: false }); setNotice(message); retry()
  }
  return <AppShell>
    <Header currency={user.primary_currency} currencyChangeAllowed={user.currency_change_allowed} activePage={page} user={data.user} logoutBusy={busy} onAction={onAction} />
    {page !== 'Загрузить чек' && (pendingError || pendingReceipts.length > 0) && <div className="container pending-receipts">
      {pendingError && <AuthMessage variant="info">{pendingError} <button onClick={() => setPendingAttempt(value => value + 1)}>Повторить</button></AuthMessage>}
      {pendingReceipts.length > 0 && <AuthMessage variant="info">Незавершённые чеки
        <ul>{pendingReceipts.map(receipt => <li key={receipt.pending_receipt_id}><button className="text-action" onClick={() => openPending(receipt)}>Продолжить: {receipt.analysis.receipt.merchant || 'Чек'} · {money(receipt.analysis.receipt.total, user.primary_currency)} (предварительно, валюта аккаунта){receipt.analysis.receipt.date ? ' · ' + receipt.analysis.receipt.date : ''}</button></li>)}</ul>
      </AuthMessage>}
    </div>}
    <div hidden={page !== 'Расходы' || Boolean(selected) || adding}>
      <ExpensesPage onAdd={() => { interacted.current = true; setAdding(true); setNotice('') }} expenses={expenses} loading={state === 'loading'} error={error} onRetry={retry} onOpen={expense => { setSelected(expense); setNotice('') }} />
    </div>
    {page === 'Расходы' && adding && <AddExpensePage currency={user.primary_currency} invalidate={invalidate} onGuard={onGuard} onCancel={() => { leaveDetail() }}
      onCreated={expense => { setExpenses(rows => [expense, ...rows.filter(row => row.id !== expense.id)]); setAdding(false); setGuard({ dirty: false, busy: false }); setNotice('Расход добавлен.'); retry() }} />}
    {page === 'Расходы' && selected && <ExpenseDetailPage key={selected.id} expense={selected} invalidate={invalidate} onGuard={onGuard}
      onBack={() => { if (leaveDetail()) retry() }}
      onSaved={updated => { setSelected(updated); setExpenses(rows => rows.map(row => row.id === updated.id ? updated : row)) }}
      onRemoved={removed} />}
    {page === 'Загрузить чек' && <ReceiptUploadPage key={restored?.pending_receipt_id ?? 'new'} initialPending={restored} onResolved={resolved} ref={receiptFlow} invalidate={invalidate} onDone={message => { setPage('Главная'); setNotice(message); retry() }} />}
    {page === 'Статистика' && <AnalyticsPage expenses={expenses} loading={state === 'loading'} error={error} onRetry={retry} />}
    {page === 'Главная' && <HomePage data={data} onAction={onAction} loading={state === 'loading'} error={error} onRetry={retry} />}
    {notice && <div className="notice" role="status">{notice}<button aria-label="Закрыть сообщение" onClick={() => setNotice('')}>×</button></div>}
  </AppShell>
}

export default function App() {
  return <Session>{(user, logout, busy, invalidate, changeCurrency) => <AuthenticatedHome changeCurrency={changeCurrency} key={user.id} user={user} logout={logout} busy={busy} invalidate={invalidate} />}</Session>
}
