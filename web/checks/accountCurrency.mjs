import assert from 'node:assert/strict'
import fs from 'node:fs'
import ts from 'typescript'
const load = async (file, replace = source => source) => {
  const source = replace(fs.readFileSync(new URL(file, import.meta.url), 'utf8'))
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText
  return import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'))
}
const { currencies, currencyLabel } = await load('../src/auth/currencies.ts')
globalThis.__accountCurrencies = currencies
const auth = await load('../src/api/auth.ts', s => s.replace("import { apiFetch, readJson } from './client'", 'const apiFetch = (...args: unknown[]) => globalThis.__accountFetch(...args); const readJson = async (value: unknown) => value;').replace("import { currencies } from '../auth/currencies'", 'const currencies = globalThis.__accountCurrencies;'))
delete globalThis.__accountCurrencies
const base = { id: 1, email: 'synthetic@example.test', name: 'Synthetic' }
const selected = { ...base, primary_currency: 'EUR', currency_selection_required: false, currency_change_allowed: true }
assert.deepEqual(Object.keys(currencies), 'EUR USD GBP CHF PLN SEK NOK DKK ISK CZK HUF RON ALL BAM MKD RSD MDL UAH BYN RUB TRY GEL AMD AZN'.split(' '))
assert.equal(currencyLabel('EUR'), 'EUR — € Euro')
assert.equal(currencyLabel('USD'), 'USD — $ US Dollar')
assert.deepEqual(auth.parseCurrentUser(selected), selected)
assert.equal(auth.needsCurrencySelection(auth.parseCurrentUser(base)), true)
assert.equal(auth.parseCurrentUser(base).primary_currency, null)
assert.equal(auth.parseCurrentUser(base).currency_change_allowed, false)
assert.equal(auth.needsCurrencySelection(auth.parseCurrentUser({ ...selected, primary_currency: null })), true)
assert.equal(auth.needsCurrencySelection(auth.parseCurrentUser({ ...selected, currency_selection_required: true })), true)
for (const invalid of [{ primary_currency: 'ZZZ' }, { primary_currency: 12 }, { primary_currency: 'eur' }, { currency_selection_required: null }, { currency_change_allowed: 'true' }]) {
  assert.throws(() => auth.parseCurrentUser({ ...selected, ...invalid }))
}
let calls = 0
globalThis.__accountFetch = async (path, init, authenticated) => {
  calls++
  assert.equal(path, '/account/currency'); assert.equal(authenticated, true)
  assert.equal(init.method, 'PUT'); assert.deepEqual(JSON.parse(init.body), { currency: 'EUR' })
  return selected
}
assert.deepEqual(await auth.setAccountCurrency('EUR'), selected)
assert.equal(calls, 1)
delete globalThis.__accountFetch
console.log('PASS: account DTO, fail-closed old/malformed fields, exact 24 options, authenticated PUT payload/response')
