import assert from 'node:assert/strict'
import fs from 'node:fs'
import ts from 'typescript'
const currencySource = fs.readFileSync(new URL('../src/auth/currencies.ts', import.meta.url), 'utf8')
const currencyJs = ts.transpileModule(currencySource, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText
const currencyUrl = 'data:text/javascript;base64,' + Buffer.from(currencyJs).toString('base64')
const source = fs.readFileSync(new URL('../src/data/expenseAnalytics.ts', import.meta.url), 'utf8')
  .replace("from '../auth/currencies'", `from '${currencyUrl}'`)
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText
const { expenseAnalytics, expenseShare } = await import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'))
const row = (id, total, category, date = '2026-09-01') => ({ id, total, category, date, merchant: 'Shop', filename: 'manual', currency: 'EUR', currency_source: 'ACCOUNT_PRIMARY' })
const rows = [row(1, 100, 'a'), row(2, -50, 'b'), row(3, 20, 'c'), row(4, 10, 'd'), row(5, 5, 'e'), row(6, 1, 'f'), row(7, 999, 'a', '2026-08-31'), row(8, 2, 'c', '2026-09-30'), row(9, 999, 'a', '2026-10-01')]
const original = JSON.stringify(rows)
const result = expenseAnalytics(rows, '2026-09')
assert.equal(result.total, 88)
assert.equal(result.count, 7)
assert.equal(result.average, 88 / 7)
assert.deepEqual(result.categories.map(c => c.category), ['a', 'c', 'd', 'e', 'f', 'b'])
assert.deepEqual(result.largest.map(e => e.id), [1, 2, 3, 4, 5])
assert.equal(result.largest[1].total, -50)
assert.equal(result.topShare, 85 / 88 * 100)
assert.ok(Math.abs(result.segments.reduce((s, c) => s + c.width, 0) - 100) < 1e-10)
assert.equal(result.segments.length, 5)
assert.ok(Math.abs(result.segments[0].width - 100 / 138 * 100) < 1e-10)
assert.equal(JSON.stringify(rows), original)
for (const totals of [[], [0], [-2], [2, -2]]) {
 const data = expenseAnalytics(totals.map((v, i) => row(i, v, String(i))), '2026-09')
 assert.deepEqual(data.segments, [])
 assert.equal(data.topShare, null)
 assert.ok(totals.length ? Number.isFinite(data.average) : data.average === null)
 assert.ok(data.categories.every(c => c.percentage === null))
}
assert.equal(expenseShare(-5, 10), -50)
assert.equal(expenseShare(1, 0), null)
assert.equal(expenseShare(Number.MAX_VALUE, Number.MIN_VALUE), null)
assert.deepEqual(expenseAnalytics([row(2, 5, 'z'), row(1, 5, 'a')], '2026-09').largest.map(e => e.id), [1, 2])
console.log('PASS: monthly totals/count/average, boundaries, category order, positive segments, signed top-5, zero/negative, immutability, finite percentages')
