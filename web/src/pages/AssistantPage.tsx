import { useEffect, useRef, useState } from 'react'
import { askExpenseAssistant, assistantResponseText, AssistantError, validateAssistantMessage } from '../api/assistant'
import type { ConversationTurn } from '../api/assistant'
import { ApiError } from '../api/client'
import { Icon } from '../components/Icon'
import './AssistantPage.css'

const suggestions = ['Сколько я потратил в этом месяце?', 'На что я трачу больше всего?', 'Сколько я потратил в Mercadona?', 'Какие были самые крупные расходы?']
interface Message { role: 'user' | 'assistant'; text: string }
export function AssistantPage({ invalidate }: { invalidate: () => void }) {
  const [draft, setDraft] = useState('')
  const [messages, setMessages] = useState<Message[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const dialogue = useRef<ConversationTurn[]>([])
  const lock = useRef(false)
  const mounted = useRef(false)
  const input = useRef<HTMLTextAreaElement>(null)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  const submit = async () => {
    if (lock.current) return
    let message: string
    try { message = validateAssistantMessage(draft) }
    catch (e) { setError(e instanceof AssistantError ? e.message : 'Проверьте вопрос.'); return }
    lock.current = true; setBusy(true); setError(''); setDraft('')
    setMessages(rows => [...rows, { role: 'user', text: message }])
    try {
      const result = await askExpenseAssistant(message, dialogue.current)
      if (mounted.current && result.ok && result.answer?.trim()) dialogue.current.push(
        { role: 'user', content: message }, { role: 'assistant', content: result.answer })
      if (mounted.current) setMessages(rows => [...rows, { role: 'assistant', text: assistantResponseText(result) }])
    } catch (e) {
      if (!mounted.current) return
      if (e instanceof ApiError && e.status === 401) { invalidate(); return }
      setError(e instanceof AssistantError ? e.message : 'Не удалось отправить вопрос. Попробуйте ещё раз.')
      setDraft(message)
    } finally {
      lock.current = false
      if (mounted.current) setBusy(false)
    }
  }
  return <main className="container assistant-page">
    <div className="greeting"><h1>qinndy Assistant</h1><p>Спроси что-нибудь о своих расходах</p></div>
    <section className="card assistant-card" aria-label="Ассистент расходов">
      <div className="assistant-suggestions" aria-label="Примеры вопросов">{suggestions.map(text => <button key={text} disabled={busy} onClick={() => { setDraft(text); setError(''); input.current?.focus() }}>{text}</button>)}</div>
      <div className="assistant-messages" role="log" aria-label="Вопросы и ответы" aria-live="polite">{messages.map((message, index) => <article key={index} className={`assistant-message ${message.role}`}><strong>{message.role === 'user' ? 'Вы' : 'qinndy Assistant'}</strong><div>{message.text}</div></article>)}</div>
      {busy && <p role="status">Ищу ответ…</p>}
      {error && <p className="assistant-error" role="alert">{error}</p>}
      <form className="assistant-compose" aria-busy={busy} onSubmit={e => { e.preventDefault(); void submit() }}>
        <label htmlFor="assistant-question">Ваш вопрос</label>
        <div><textarea id="assistant-question" ref={input} rows={3} placeholder="Спроси о своих расходах…" value={draft} disabled={busy} onChange={e => { setDraft(e.target.value); setError('') }} onKeyDown={e => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void submit() }
        }} /><button type="submit" aria-label="Отправить вопрос" disabled={busy || !draft.trim()}><Icon name="arrow" /></button></div>
        <p>Можно уточнять предыдущие вопросы. Enter — отправить, Shift+Enter — новая строка.</p>
      </form>
    </section>
  </main>
}
