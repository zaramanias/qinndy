// Node assert checks + existing browser automation. No test dependency install.
// QINNDY_PLAYWRIGHT_MODULE=/path/to/playwright/index.mjs node checks/currencyOnboarding.browser.mjs
import assert from 'node:assert/strict'
const { chromium } = await import(process.env.QINNDY_PLAYWRIGHT_MODULE || 'playwright')
const browser = await chromium.launch({ headless: true,
  ...(process.env.QINNDY_BROWSER_EXECUTABLE ? { executablePath: process.env.QINNDY_BROWSER_EXECUTABLE } : {}),
})
const origin = process.env.QINNDY_WEB_CHECK_ORIGIN || 'http://127.0.0.1:5179'
const account = (currency = null, allowed = false) => ({ id: 1, name: 'Synthetic', email: 'synthetic@example.test', primary_currency: currency, currency_selection_required: currency === null, currency_change_allowed: allowed })
let passed = 0
async function flow({ initial = account(), restored = true, put = async () => account('EUR') } = {}, check) {
  const context = await browser.newContext({ viewport: { width: 393, height: 852 } })
  await context.addInitScript(restored => {
    if (restored && !sessionStorage.getItem('fixture-seeded')) {
      localStorage.setItem('qinndy_access_token', 'synthetic-token'); sessionStorage.setItem('fixture-seeded', 'yes')
    }
  }, restored)
  const calls = []
  await context.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url())
    if (url.origin === 'http://127.0.0.1:8000') {
      calls.push({ path: url.pathname, method: req.method(), body: req.postDataJSON(), headers: req.headers() })
      let body = [], status = 200
      if (url.pathname === '/auth/me') body = initial
      else if (url.pathname === '/auth/login') body = { access_token: 'synthetic-token', token_type: 'bearer', expires_in: 86400 }
      else if (url.pathname === '/auth/logout') body = { status: 'ok' }
      else if (url.pathname === '/account/currency') {
        const result = await put(calls)
        status = result.status ?? 200; body = result.body ?? result
      }
      await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body), headers: { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' } })
    } else if (url.origin === origin) await route.continue()
    else await route.abort()
  })
  const page = await context.newPage()
  page.setDefaultTimeout(7000)
  try { await page.goto(origin); await check(page, calls); passed++ }
  finally { await context.close() }
}
const picker = page => page.getByRole('heading', { name: 'Выберите основную валюту' })
const main = page => page.getByRole('navigation', { name: 'Основная навигация' })
const submit = page => page.getByRole('button', { name: 'Подтвердить валюту' })
const login = async page => {
  await page.locator('.landing-header').getByRole('button', { name: 'Войти', exact: true }).click()
  await page.getByLabel('Email', { exact: true }).fill('synthetic@example.test')
  await page.getByLabel('Пароль', { exact: true }).fill('synthetic-password')
  await page.getByRole('button', { name: 'Войти', exact: true }).click()
}
try {
  for (const restored of [false, true]) {
    await flow({ restored }, async (page, calls) => {
      if (!restored) await login(page)
      await picker(page).waitFor()
      assert.equal(await main(page).count(), 0)
      assert.equal(await submit(page).isDisabled(), true)
      assert.equal(await page.locator('option[value="EUR"]').innerText(), 'EUR — € Euro')
      assert.equal(await page.locator('option[value="USD"]').innerText(), 'USD — $ US Dollar')
      assert.equal(calls.filter(c => c.path === '/expenses' || c.path.startsWith('/receipts')).length, 0)
      await page.getByLabel('Основная валюта').selectOption('EUR')
      await submit(page).click()
      await main(page).waitFor()
      const puts = calls.filter(c => c.path === '/account/currency')
      assert.equal(puts.length, 1); assert.equal(puts[0].method, 'PUT')
      assert.deepEqual(puts[0].body, { currency: 'EUR' })
      assert.equal(puts[0].headers.authorization, 'Bearer synthetic-token')
    })
  }
  for (const restored of [false, true]) {
    await flow({ restored, initial: account('GBP') }, async page => {
      if (!restored) await login(page)
      await main(page).waitFor(); assert.equal(await picker(page).count(), 0)
      await page.getByRole('button', { name: 'Меню пользователя' }).click()
      assert.ok((await page.locator('#profile-dropdown').innerText()).includes('GBP — £ British Pound'))
      assert.equal(await page.getByRole('button', { name: 'Изменить валюту' }).count(), 0)
    })
  }
  await flow({ initial: { id: 1, email: 'synthetic@example.test', name: 'Old backend' } }, async page => {
    await picker(page).waitFor(); assert.equal(await main(page).count(), 0)
  })
  await flow({ initial: account('ZZZ') }, async page => {
    await page.getByText('Сервер вернул некорректный ответ.', { exact: true }).waitFor()
    assert.equal(await main(page).count(), 0)
  })
  let tries = 0
  await flow({ put: async () => ++tries === 1 ? { status: 503, body: {} } : account('EUR') }, async page => {
    await picker(page).waitFor(); await page.getByLabel('Основная валюта').selectOption('EUR'); await submit(page).click()
    await page.getByRole('alert').waitFor(); assert.equal(await main(page).count(), 0)
    await submit(page).click(); await main(page).waitFor(); assert.equal(tries, 2)
  })
  for (const response of [account('ZZZ'), account(), { ...account('EUR'), currency_selection_required: true }, { ...account('EUR'), id: 2 }]) {
    await flow({ put: async () => response }, async page => {
      await picker(page).waitFor(); await page.getByLabel('Основная валюта').selectOption('EUR'); await submit(page).click()
      await page.getByRole('alert').waitFor(); assert.equal(await main(page).count(), 0)
    })
  }
  let release
  const pending = new Promise(resolve => { release = resolve })
  await flow({ put: async () => { await pending; return account('EUR') } }, async (page, calls) => {
    await picker(page).waitFor(); await page.getByLabel('Основная валюта').selectOption('EUR')
    await page.locator('form').evaluate(form => { form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })) })
    await page.getByText('Сохраняем валюту…').waitFor()
    assert.equal(await submit(page).isDisabled(), true)
    await page.waitForFunction(() => document.querySelector('form')?.getAttribute('aria-busy') === 'true')
    release(); await main(page).waitFor()
    assert.equal(calls.filter(c => c.path === '/account/currency').length, 1)
  })
  await flow({}, async page => {
    await picker(page).waitFor(); await page.reload(); await picker(page).waitFor()
    await page.goto(origin + '/expenses'); await picker(page).waitFor()
    await page.goBack(); await picker(page).waitFor()
    assert.equal(await main(page).count(), 0)
    await page.getByRole('button', { name: 'Выйти', exact: true }).click()
    await page.getByRole('heading', { name: 'Понимайте, куда уходят деньги.', exact: true }).waitFor()
    assert.equal(await page.evaluate(() => localStorage.getItem('qinndy_access_token')), null)
  })
  await flow({ initial: account('EUR', true), put: async () => account('GBP', false) }, async page => {
    await main(page).waitFor(); await page.getByRole('button', { name: 'Меню пользователя' }).click()
    await page.getByRole('button', { name: 'Изменить валюту' }).click(); await picker(page).waitFor()
    await page.getByLabel('Основная валюта').selectOption('GBP'); await submit(page).click(); await main(page).waitFor()
    await page.getByRole('button', { name: 'Меню пользователя' }).click()
    assert.ok((await page.locator('#profile-dropdown').innerText()).includes('GBP — £ British Pound'))
    assert.equal(await page.getByRole('button', { name: 'Изменить валюту' }).count(), 0)
  })
  await flow({}, async (page, calls) => {
    await picker(page).waitFor(); await page.getByLabel('Основная валюта').selectOption('EUR')
    await page.evaluate(() => localStorage.setItem('qinndy_access_token', 'other-session'))
    const restored = page.waitForResponse(r => r.url().endsWith('/auth/me'))
    await submit(page).click(); await restored; await picker(page).waitFor()
    assert.equal(await main(page).count(), 0)
    assert.equal(calls.filter(c => c.path === '/account/currency').length, 0)
  })
  await flow({ initial: account('EUR', true), put: async () => ({ status: 409, body: {} }) }, async page => {
    await main(page).waitFor(); await page.getByRole('button', { name: 'Меню пользователя' }).click()
    await page.getByRole('button', { name: 'Изменить валюту' }).click(); await picker(page).waitFor()
    await page.getByLabel('Основная валюта').selectOption('GBP'); await submit(page).click()
    await page.getByRole('alert').waitFor(); assert.equal(await main(page).count(), 0)
    await page.getByRole('button', { name: 'Отмена', exact: true }).click(); await main(page).waitFor()
    await page.getByRole('button', { name: 'Меню пользователя' }).click()
    assert.ok((await page.locator('#profile-dropdown').innerText()).includes('EUR — € Euro'))
  })
  let finishSave
  const delayed = new Promise(resolve => { finishSave = resolve })
  await flow({ put: async () => { await delayed; return account('EUR') } }, async page => {
    await picker(page).waitFor(); await page.getByLabel('Основная валюта').selectOption('EUR'); await submit(page).click()
    await page.getByText('Сохраняем валюту…').waitFor()
    await page.evaluate(() => localStorage.setItem('qinndy_access_token', 'other-session'))
    const restored = page.waitForResponse(r => r.url().endsWith('/auth/me'))
    finishSave(); await restored; await picker(page).waitFor()
    assert.equal(await main(page).count(), 0)
  })
  console.log(`PASS: ${passed} isolated browser flows (login/restore/gate/save/retry/double-submit/navigation/profile/session identity)`)
} finally { await browser.close() }
