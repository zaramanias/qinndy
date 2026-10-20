// Same isolated Node assert/browser pattern as currencyOnboarding.browser.mjs.
import assert from 'node:assert/strict'
const { chromium } = await import(process.env.QINNDY_PLAYWRIGHT_MODULE || 'playwright')
const browser = await chromium.launch({ headless: true,
  ...(process.env.QINNDY_BROWSER_EXECUTABLE ? { executablePath: process.env.QINNDY_BROWSER_EXECUTABLE } : {}),
})
const origin = process.env.QINNDY_WEB_CHECK_ORIGIN || 'http://127.0.0.1:5179'
const parts = Object.fromEntries(new Intl.DateTimeFormat('en', { year: 'numeric', month: '2-digit', timeZone: 'Europe/Madrid' }).formatToParts(new Date()).map(p => [p.type, p.value]))
const day = `${parts.year}-${parts.month}-15`
const row = (currency, id = 1, total = 30) => ({ id, date: day, merchant: `Synthetic ${id}`, category: 'groceries', total, filename: 'manual', currency, currency_source: currency ? 'ACCOUNT_PRIMARY' : null })
const token = code => ({ EUR: '€', USD: '$', GBP: '£', PLN: 'zł' })[code] ?? code ?? '—'
const pending = [{ pending_receipt_id: 'synthetic-pending', analysis: { receipt: { merchant: 'Synthetic pending', category: 'groceries', total: 3, date: day } } }]
let passed = 0
async function flow(rows, check, drafts = []) {
  const context = await browser.newContext({ viewport: { width: 393, height: 852 }, timezoneId: 'Europe/Madrid' })
  await context.addInitScript(() => localStorage.setItem('qinndy_access_token', 'synthetic-token'))
  const writes = [], receiptRequests = []
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url())
    if (url.origin === origin) { await route.continue(); return }
    if (url.origin !== 'http://127.0.0.1:8000') { await route.abort(); return }
    let body = []
    if (url.pathname === '/auth/me') body = { id: 1, email: 'synthetic@example.test', name: 'Synthetic', primary_currency: 'GBP', currency_selection_required: false, currency_change_allowed: false }
    if (url.pathname.startsWith('/receipts')) receiptRequests.push(url.pathname)
    if (url.pathname === '/receipts/pending') body = drafts
    if (url.pathname === '/expenses') {
      body = rows
      if (request.method() === 'POST') {
        const fields = request.postDataJSON(); writes.push(fields)
        body = { ...row('GBP', 100), ...fields, filename: 'manual' }
      }
    }
    await route.fulfill({ status: request.method() === 'POST' ? 201 : 200, contentType: 'application/json', body: JSON.stringify(body), headers: { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' } })
  })
  const page = await context.newPage(); page.setDefaultTimeout(7000)
  const errors = []; page.on('pageerror', e => errors.push(e.message))
  try {
    await page.goto(origin)
    await page.getByRole('navigation', { name: 'Основная навигация' }).waitFor()
    await page.waitForFunction(() => { const home = document.querySelector('.home-page'); return home && !home.innerText.includes('Загружаем расходы') })
    assert.deepEqual(await page.getByRole('navigation', { name: 'Основная навигация' }).getByRole('button').allTextContents(), ['Главная', 'Расходы', 'Статистика', 'Ассистент'])
    assert.equal(await page.locator('input[type="file"], [capture], .pending-receipts, .receipt-upload').count(), 0)
    assert.equal(await page.getByRole('button', { name: /Загрузить чек|Продолжить:|Подтвердить$/ }).count(), 0)
    await check(page, writes)
    assert.equal(await page.locator('input[type="file"], [capture], .pending-receipts, .receipt-upload').count(), 0)
    assert.deepEqual(receiptRequests, [], 'Dashboard must never call receipt lifecycle endpoints')
    assert.deepEqual(errors, [])
    passed++
  } finally { await context.close() }
}
const nav = (page, name) => page.getByRole('navigation', { name: 'Основная навигация' }).getByRole('button', { name, exact: true }).click()
try {
  for (const [name, rows, expected, notice] of [
    ['GBP', [row('GBP')], '30,00 £', null],
    ['EUR', [row('EUR')], '30,00 €', null],
    ['USD', [row('USD')], '30,00 $', null],
    ['PLN', [row('PLN')], '30,00 zł', null],
    ['CHF', [row('CHF')], '30,00 CHF', null],
    ['GBP + UNKNOWN', [row('GBP'), row(null, 2, 999)], '30,00 £', 'Без указанной валюты: 1'],
    ['EUR + UNKNOWN', [row('EUR'), row(null, 2, 999)], '30,00 €', 'Без указанной валюты: 1'],
    ['UNKNOWN', [row(null, 2, 999)], '—', 'Нет расходов с указанной валютой'],
    ['mixed', [row('EUR'), row('GBP', 2, 20)], '—', 'Расходы в разных валютах'],
    ['empty', [], '—', null],
  ]) {
    await flow(rows, async page => {
      assert.equal(await page.locator('.hero-amount').innerText(), expected, name)
      if (notice) assert.ok((await page.locator('.home-page').innerText()).includes(notice))
      for (const e of rows) {
        const amount = `${e.total.toFixed(2).replace('.', ',')} ${token(e.currency)}`
        assert.ok((await page.locator('.recent-card').innerText()).includes(amount))
      }
      if (!rows.some(e => e.currency === 'EUR')) assert.ok(!(await page.locator('body').innerText()).includes('€'))
      await nav(page, 'Расходы')
      const history = page.locator('.expenses-page')
      await page.getByPlaceholder('Поиск по магазину').fill('Synthetic')
      assert.ok((await history.locator('.expenses-results').innerText()).includes(expected))
      if (notice) assert.ok((await history.innerText()).includes(notice))
      for (const e of rows) assert.ok((await history.innerText()).includes(`${e.total.toFixed(2).replace('.', ',')} ${token(e.currency)}`))
      await nav(page, 'Статистика')
      const analytics = page.locator('.analytics-page')
      assert.equal(await analytics.locator('.analytics-summary strong').first().innerText(), expected)
      if (notice) assert.ok((await analytics.innerText()).includes(notice))
      assert.equal(await analytics.locator('.analytics-columns').count(), expected === '—' ? 0 : 1)
      if (name === 'mixed') assert.ok(!(await analytics.innerText()).includes('50,00'))
      if (name.includes('UNKNOWN') && rows.some(e => e.currency)) {
        assert.equal(await analytics.locator('.analytics-summary strong').last().innerText(), expected)
        assert.ok(!(await analytics.locator('.analytics-columns').innerText()).includes('999'))
      }
      if (name === 'empty') assert.ok((await analytics.innerText()).includes('За этот месяц расходов нет'))
    })
  }
  // A sole pending mobile receipt must not auto-open a Web confirmation page.
  await flow([row('GBP')], async page => {
    assert.equal(await page.locator('.hero-amount').innerText(), '30,00 £')
    assert.equal(await page.locator('.pending-receipts').count(), 0)
  }, pending)
  await flow([row('GBP')], async (page, writes) => {
    assert.equal(await page.locator('.pending-receipts').count(), 0)
    await nav(page, 'Расходы')
    await page.getByRole('button', { name: 'Добавить расход', exact: true }).click()
    await page.getByLabel('Сумма (£)', { exact: true }).fill('12.5')
    await page.getByLabel('Магазин / место').fill('Synthetic new')
    const leaveDialog = page.waitForEvent('dialog')
    const navigation = nav(page, 'Главная')
    const dialog = await leaveDialog
    assert.match(dialog.message(), /несохранённые изменения/)
    await dialog.dismiss()
    await navigation
    assert.equal(await page.getByLabel('Магазин / место').inputValue(), 'Synthetic new')
    await page.locator('.add-expense select').selectOption('groceries')
    await page.locator('.add-expense').getByRole('button', { name: 'Добавить расход', exact: true }).click()
    await page.locator('.notice').filter({ hasText: 'Расход добавлен.' }).waitFor()
    assert.equal(writes.length, 1)
    assert.equal(Object.hasOwn(writes[0], 'currency'), false)
    assert.equal(Object.hasOwn(writes[0], 'currency_source'), false)
  }, [...pending, { ...pending[0], pending_receipt_id: 'synthetic-second' }])
  for (const currency of [null, 'EUR', 'USD', 'GBP', 'PLN', 'CHF']) {
    await flow([row(currency)], async page => {
      await nav(page, 'Расходы')
      await page.locator('.expense-open').click()
      await page.getByLabel(`Сумма (${token(currency)})`, { exact: true }).waitFor()
    })
  }
  await flow([row('ZZZ')], async page => {
    await page.locator('.home-page').getByText('Сервер вернул некорректный список расходов.', { exact: false }).waitFor()
    assert.ok(!(await page.locator('body').innerText()).includes('ZZZ'))
    assert.equal(await page.locator('.hero-amount').innerText(), '—')
  })
  console.log(`PASS: ${passed} browser flows (Home/history/analytics, UNKNOWN/mixed/empty, new/edit labels, dashboard-only navigation/no receipt requests, unsupported DTO)`)
} finally { await browser.close() }
