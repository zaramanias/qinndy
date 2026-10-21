import assert from 'node:assert/strict'
import fs from 'node:fs'
import ts from 'typescript'
const url = source => 'data:text/javascript;base64,' + Buffer.from(ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText).toString('base64')
const clientSource = fs.readFileSync(new URL('../src/api/client.ts', import.meta.url), 'utf8')
  .replace("import { tokenStore } from '../auth/tokenStore'", "const tokenStore = { get: () => 'synthetic-token' }")
  .replace('import.meta.env.VITE_API_BASE_URL?.trim()', "'https://api.example.test'")
  .replace('import.meta.env.DEV', 'false')
const clientUrl = url(clientSource)
const source = fs.readFileSync(new URL('../src/api/assistant.ts', import.meta.url), 'utf8').replace("from './client'", `from '${clientUrl}'`)
const { parseAssistantResponse: parse, validateAssistantMessage: validate, askExpenseAssistant: ask, assistantResponseText: text, assistantTools, boundedAssistantHistory: history } = await import(url(source))
const { ApiError, apiFetch } = await import(clientUrl)
const valid = { schema_version: 'expense-assistant-v1', request_id: 'a'.repeat(32), ok: true, status: 'ANSWERED', answer: 'Всего 21,75 EUR.\nБез конвертации.', tool: 'spend_summary', tool_calls: 1, data: { totals: [{ currency: 'EUR', value: '21.75' }] }, warnings: ['PRIVATE_WARNING'], reference_date: '2030-01-01' }
assert.deepEqual(parse(valid), valid)
assert.equal(text(parse(valid)), valid.answer)
assert.deepEqual(assistantTools, ['spend_summary', 'top_expenses', 'spend_by_group', 'compare_periods', 'list_expenses', 'receipt_items'])
for (const tool of assistantTools) assert.equal(parse({ ...valid, tool }).tool, tool)
const envelope = (status, answer = null) => ({ ...valid, status, answer, ok: ['ANSWERED', 'UNSUPPORTED', 'CLARIFICATION_REQUIRED'].includes(status), tool: null, tool_calls: 0, data: null })
for (const [status, fallback] of [
  ['CLARIFICATION_REQUIRED', 'Уточните вопрос, пожалуйста.'],
  ['UNSUPPORTED', 'Пока я не могу ответить на этот вопрос о расходах.'],
  ['INVALID_INPUT', 'Проверьте вопрос и попробуйте ещё раз.'],
  ['INVALID_MODEL_OUTPUT', 'Не удалось обработать ответ. Попробуйте ещё раз.'],
  ['PROVIDER_UNAVAILABLE', 'Ассистент временно недоступен. Попробуйте ещё раз.'],
  ['TOOL_ERROR', 'Не удалось получить данные о расходах. Попробуйте ещё раз.'],
]) {
  assert.equal(text(parse(envelope(status))), fallback)
  const supplied = '  Backend prose EUR\nбез изменений  '
  assert.equal(text(parse(envelope(status, supplied))), ['CLARIFICATION_REQUIRED', 'UNSUPPORTED'].includes(status) ? supplied : fallback)
}
for (const change of [
  { schema_version: 'v2' }, { request_id: 'A'.repeat(32) }, { request_id: 'bad' }, { ok: 'true' },
  { status: 'UNKNOWN' }, { answer: 123 }, { answer: 'x'.repeat(8193) }, { tool: 'product_summary' },
  { tool_calls: -1 }, { tool_calls: 2 }, { tool_calls: 0.5 }, { tool_calls: '1' },
  { warnings: 'warning' }, { warnings: [1] }, { warnings: Array(17).fill('w') },
  { data: [] }, { data: 'raw' }, { data: { bad: NaN } }, { data: { nested: [undefined] } },
  { reference_date: null }, { extra: true },
]) assert.throws(() => parse({ ...valid, ...change }))
for (const key of Object.keys(valid)) { const missing = { ...valid }; delete missing[key]; assert.throws(() => parse(missing)) }
for (const malformed of [null, [], 'text', 3]) assert.throws(() => parse(malformed))
// Validate the declared envelope fields without inventing cross-field rules.
for (const change of [{ ok: false }, { tool: null }, { data: null }, { tool_calls: 0 }]) {
  assert.deepEqual(parse({ ...valid, ...change }), { ...valid, ...change })
}
assert.deepEqual(parse({ ...valid, ok: false, tool: null, tool_calls: 0, data: null }), { ...valid, ok: false, tool: null, tool_calls: 0, data: null })
assert.deepEqual(parse({ ...envelope('TOOL_ERROR'), ok: true }), { ...envelope('TOOL_ERROR'), ok: true })
for (const input of ['', ' \n ', 'x'.repeat(4097), 'я'.repeat(2049), '😀'.repeat(1025)]) assert.throws(() => validate(input))
assert.equal(validate(' вопрос '), 'вопрос')
assert.equal(validate('x'.repeat(4096)).length, 4096)
assert.equal(validate('я'.repeat(2048)).length, 2048)
const calls = []
let next = new Response(JSON.stringify(valid), { status: 200 })
const originalFetch = globalThis.fetch
globalThis.fetch = async (path, init) => { calls.push({ path, init }); return next }
try {
  await ask(' вопрос ')
  assert.equal(calls[0].path, 'https://api.example.test/assistant/expenses')
  assert.equal(calls[0].init.method, 'POST')
  assert.deepEqual(JSON.parse(calls[0].init.body), { message: 'вопрос' })
  assert.equal(calls[0].init.headers.get('Authorization'), 'Bearer synthetic-token')
  assert.equal(calls[0].init.headers.get('Content-Type'), 'application/json')
  for (const input of [' ', 'я'.repeat(2049)]) await assert.rejects(ask(input))
  assert.equal(calls.length, 1)
  for (const [status, body] of [[503, envelope('TOOL_ERROR')], [503, envelope('PROVIDER_UNAVAILABLE')], [502, envelope('INVALID_MODEL_OUTPUT')]]) {
    next = new Response(JSON.stringify(body), { status })
    assert.equal((await ask('вопрос')).status, body.status)
  }
  // Other consumers still reject these HTTP statuses by default.
  next = new Response('{}', { status: 503 })
  await assert.rejects(apiFetch('/expenses'), error => error instanceof ApiError && error.status === 503)
  for (const status of [401, 403, 413, 422, 429, 500]) {
    next = new Response('{"detail":"PRIVATE_INTERNAL"}', { status })
    await assert.rejects(ask('вопрос'), error => status === 401 ? error instanceof ApiError : !error.message.includes('PRIVATE_INTERNAL'))
  }
  next = new Response(JSON.stringify({ ...valid, status: 'bad' }))
  await assert.rejects(ask('вопрос'), /некорректный ответ/)
  next = new Response('not json')
  await assert.rejects(ask('вопрос'), /некорректный ответ/)
  globalThis.fetch = async () => { throw new Error('PRIVATE_NETWORK') }
  await assert.rejects(ask('вопрос'), error => !error.message.includes('PRIVATE_NETWORK') && error.message.includes('попробуйте'))
} finally { globalThis.fetch = originalFetch }
console.log('PASS: strict assistant DTO/status/tool/JSON validation, verbatim prose, UTF-8 limits, exact authenticated request, safe errors and unchanged default HTTP handling')

assert.equal(history(Array.from({ length: 12 }, (_, i) => ({ role: 'user', content: `turn ${i}` })))[0].content, 'turn 4')
assert.equal(history(Array.from({ length: 8 }, () => ({ role: 'user', content: 'я'.repeat(2048) }))).length, 4)
assert.deepEqual(history([{ role: 'user', content: 'old' }, { role: 'assistant', content: '😀'.repeat(1025) }]), [])
console.log('PASS: bounded conversation history: whole last 8 turns, multibyte/combined limits')
