import assert from 'node:assert/strict'
import fs from 'node:fs'
import ts from 'typescript'
const modules = new Map()
async function moduleUrl(file) {
  if (modules.has(file)) return modules.get(file)
  let source = fs.readFileSync(new URL(file, import.meta.url), 'utf8')
  source = source.replace("import { apiFetch, readJson } from './client'", 'const apiFetch = (...args: unknown[]) => globalThis.__expenseFetch(...args); const readJson = async (value: unknown) => value;')
  let js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText
  const imports = [...js.matchAll(/from ['"]([.][^'"]+)['"]/g)]
  for (const match of imports) {
    const relative = new URL(match[1] + '.ts', new URL(file, import.meta.url))
    const url = await moduleUrl(relative.href)
    js = js.replace(match[0], `from '${url}'`)
  }
  const url = 'data:text/javascript;base64,' + Buffer.from(js).toString('base64')
  modules.set(file, url); return url
}
const load = async file => import(await moduleUrl(file))
const { parseExpense, getExpenses, createExpense, updateExpense } = await load('../src/api/expenses.ts')
const { money, currencySummary, expenseAnalytics } = await load('../src/data/expenseAnalytics.ts')
const { filterExpenses } = await load('../src/data/expenseFilters.ts')
const { homeData } = await load('../src/data/homeData.ts')
const raw = { id: 1, merchant: 'Synthetic', category: 'groceries', total: 30, date: '2030-09-15', filename: 'manual' }
const row = (currency, id = 1, total = 30, category = 'groceries') => parseExpense({ ...raw, id, total, category, currency, currency_source: currency ? 'ACCOUNT_PRIMARY' : null })
for (const currency of ['EUR', 'GBP', 'PLN']) assert.equal(row(currency).currency, currency)
assert.equal(parseExpense(raw).currency, null)
assert.equal(parseExpense(raw).currency_source, null)
assert.equal(row(null).currency, null)
for (const currency of ['ZZZ', 'eur', '', 3]) assert.throws(() => row(currency))
assert.throws(() => parseExpense({ ...raw, currency_source: 3 }))
const normalize = text => text.replaceAll('\u00a0', ' ')
for (const [code, token] of Object.entries({ EUR: '€', USD: '$', GBP: '£', PLN: 'zł', UAH: '₴', RUB: '₽', TRY: '₺', GEL: '₾', AMD: '֏', AZN: '₼' })) {
  assert.equal(normalize(money(21.75, code)), `21,75 ${token}`)
}
for (const code of ['CHF', 'SEK', 'NOK', 'DKK', 'ISK', 'CZK', 'HUF', 'RON', 'ALL', 'BAM', 'MKD', 'RSD', 'MDL', 'BYN']) {
  assert.equal(normalize(money(21.75, code)), `21,75 ${code}`)
}
for (const code of ['ZZZ', 'eur', '']) assert.equal(money(21.75, code), '21,75 —')
assert.equal(money(12.5, null), '12,50 —')
assert.equal(money(null, null), '—')
for (const currency of ['EUR', 'GBP']) {
  const result = expenseAnalytics([row(currency), row(currency, 2, 10, 'home')], '2030-09')
  assert.equal(result.total, 40); assert.equal(result.average, 20); assert.equal(result.currency, currency)
  assert.deepEqual(result.categories.map(c => c.percentage), [75, 25])
}
const partial = [row('GBP'), row(null, 2, 999), row('GBP', 3, 10, 'home')]
const snapshot = JSON.stringify(partial)
const result = expenseAnalytics(partial, '2030-09')
assert.equal(result.total, 40); assert.equal(result.average, 20); assert.equal(result.unknownCount, 1)
assert.match(result.notice, /Без указанной валюты: 1/)
assert.deepEqual(result.largest.map(e => e.id), [1, 3])
assert.deepEqual(result.categories.map(c => c.total), [30, 10])
assert.equal(JSON.stringify(partial), snapshot)
for (const rows of [[], [row(null)], [row('EUR'), row('GBP', 2)], [row('EUR'), row('GBP', 2, 0)]]) {
  const data = expenseAnalytics(rows, '2030-09')
  assert.equal(data.total, null); assert.equal(data.average, null)
  assert.deepEqual(data.categories, []); assert.deepEqual(data.largest, []); assert.deepEqual(data.segments, [])
  if (rows.length === 1) assert.match(data.notice, /Нет расходов с указанной валютой/)
  if (rows.length > 1) assert.match(data.notice, /разных валютах/)
}
const mixed = [row('EUR'), row('GBP', 2, 10, 'home'), row(null, 3, 999)]
assert.equal(currencySummary(mixed).total, null)
const filtered = filterExpenses(mixed, { search: '', category: 'groceries', month: '2030-09' })
assert.equal(currencySummary(filtered).total, 30)
assert.equal(currencySummary(filtered).currency, 'EUR')
assert.equal(currencySummary(filtered).unknownCount, 1)
const overflow = expenseAnalytics([row('EUR', 1, Number.MAX_VALUE), row('EUR', 2, -Number.MAX_VALUE, 'home'), row('EUR', 3, Number.MAX_VALUE)], '2030-09')
assert.equal(overflow.total, null); assert.deepEqual(overflow.categories, [])
const home = homeData(partial, { name: 'Synthetic', email: 'synthetic@example.test' }, new Date(2030, 8, 15))
assert.equal(home.total, 40); assert.equal(home.top.total, 30); assert.equal(home.recent.find(e => e.id === 2).currency, null)
assert.equal(home.previous.total, null)
const calls = []
globalThis.__expenseFetch = async (path, init, authenticated) => {
  calls.push({ path, init, authenticated })
  return path === '/expenses' && !init ? { json: async () => [{ ...raw, currency: 'GBP', currency_source: 'ACCOUNT_PRIMARY' }] } : { ...raw, currency: 'GBP', currency_source: 'ACCOUNT_PRIMARY' }
}
assert.equal((await getExpenses())[0].currency, 'GBP')
assert.equal((await createExpense(raw)).currency, 'GBP')
assert.equal((await updateExpense(1, raw)).currency, 'GBP')
for (const call of calls) {
  assert.equal(call.authenticated, true)
  if (call.init) {
    const body = JSON.parse(call.init.body)
    assert.equal(Object.hasOwn(body, 'currency'), false); assert.equal(Object.hasOwn(body, 'currency_source'), false)
  }
}
delete globalThis.__expenseFetch
console.log('PASS: Expense DTO/whitelist, shared formatter, single/mixed/UNKNOWN/empty, categories/rankings, filtered totals, Home and write payloads')
