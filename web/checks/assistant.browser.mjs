import assert from 'node:assert/strict'
const { chromium } = await import(process.env.QINNDY_PLAYWRIGHT_MODULE || 'playwright')
const browser = await chromium.launch({ headless: true, ...(process.env.QINNDY_BROWSER_EXECUTABLE ? { executablePath: process.env.QINNDY_BROWSER_EXECUTABLE } : {}) })
const origin = process.env.QINNDY_WEB_CHECK_ORIGIN || 'http://127.0.0.1:5179'
const answer = 'Всего 21,75 EUR.\nОтвет backend без замены валюты.'
const dto = (status = 'ANSWERED', prose = null) => ({ schema_version: 'expense-assistant-v1', request_id: 'a'.repeat(32), ok: ['ANSWERED', 'UNSUPPORTED', 'CLARIFICATION_REQUIRED'].includes(status), status, answer: status === 'ANSWERED' ? answer : prose, tool: status === 'ANSWERED' ? 'spend_summary' : null, tool_calls: status === 'ANSWERED' ? 1 : 0, data: status === 'ANSWERED' ? { PRIVATE_DATA: 99999 } : null, warnings: ['PRIVATE_WARNING'], reference_date: '2030-01-01' })
const expense = { id: 1, merchant: 'Synthetic shop', date: '2030-01-01', category: 'groceries', total: 10, filename: 'manual synthetic', currency: 'EUR', currency_source: 'ACCOUNT_PRIMARY' }
let passed = 0
const nav = (page, name) => page.getByRole('navigation', { name: 'Основная навигация' }).getByRole('button', { name, exact: true }).click()
async function flow(check, respond = async () => ({ status: 200, body: dto() }), width = 393) {
  const context = await browser.newContext({ viewport: { width, height: 852 } })
  await context.addInitScript(() => localStorage.setItem('qinndy_access_token', 'synthetic-token'))
  const calls = [], errors = []
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url())
    if (url.origin === origin) return route.continue()
    if (url.origin !== 'http://127.0.0.1:8000') return route.abort()
    calls.push({ path: url.pathname, method: request.method(), body: request.postData(), headers: request.headers() })
    let result = { status: 200, body: {} }
    if (url.pathname === '/auth/me') result.body = { id: 1, email: 'synthetic@example.test', name: 'Synthetic', primary_currency: 'EUR', currency_selection_required: false, currency_change_allowed: false }
    else if (url.pathname === '/expenses') result.body = [expense]
    else if (url.pathname === '/assistant/expenses') result = await respond()
    if (result.abort) return route.abort()
    await route.fulfill({ status: result.status, contentType: 'application/json', body: JSON.stringify(result.body), headers: { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' } })
  })
  const page = await context.newPage(); page.setDefaultTimeout(7000)
  page.on('pageerror', e => errors.push(e.message))
  try {
    await page.goto(origin)
    await page.getByRole('navigation', { name: 'Основная навигация' }).waitFor()
    await page.waitForFunction(() => !document.querySelector('.home-page')?.innerText.includes('Загружаем расходы'))
    assert.deepEqual(await page.getByRole('navigation').getByRole('button').allTextContents(), ['Главная', 'Расходы', 'Статистика', 'Ассистент'])
    await check(page, calls)
    assert.deepEqual(errors, [])
    assert.equal(calls.filter(c => c.path === '/assistant/product' || c.path.startsWith('/receipts/') || (c.path.startsWith('/expenses') && c.method !== 'GET')).length, 0)
    passed++
  } finally { await context.close() }
}
const questions = calls => calls.filter(c => c.path === '/assistant/expenses')
const input = page => page.getByLabel('Ваш вопрос', { exact: true })
const send = page => page.getByRole('button', { name: 'Отправить вопрос', exact: true })
try {
  let release
  const waiting = new Promise(resolve => { release = resolve })
  await flow(async (page, calls) => {
    const reads = calls.filter(c => c.path === '/expenses').length
    await nav(page, 'Ассистент')
    assert.equal(questions(calls).length, 0)
    assert.equal(await send(page).isDisabled(), true)
    const chip = page.getByRole('button', { name: 'Сколько я потратил в этом месяце?', exact: true })
    await chip.click()
    assert.equal(await input(page).inputValue(), 'Сколько я потратил в этом месяце?')
    assert.equal(questions(calls).length, 0)
    await input(page).press('End'); await input(page).press('Shift+Enter')
    assert.ok((await input(page).inputValue()).includes('\n'))
    await input(page).fill('Сколько я потратил?')
    await input(page).press('Enter')
    await page.getByText('Ищу ответ…', { exact: true }).waitFor()
    await page.locator('.assistant-compose').evaluate(form => {
      form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
      form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })
    await page.waitForFunction(() => document.querySelector('.assistant-compose')?.getAttribute('aria-busy') === 'true')
    assert.equal(questions(calls).length, 1)
    assert.equal(await send(page).isDisabled(), true)
    assert.deepEqual(JSON.parse(questions(calls)[0].body), { message: 'Сколько я потратил?' })
    assert.equal(questions(calls)[0].method, 'POST')
    assert.equal(questions(calls)[0].headers.authorization, 'Bearer synthetic-token')
    release()
    await page.locator('.assistant-message.assistant').waitFor()
    assert.equal(await page.locator('.assistant-message.user div').innerText(), 'Сколько я потратил?')
    assert.equal(await page.locator('.assistant-message.assistant div').innerText(), answer)
    const text = await page.locator('.assistant-page').innerText()
    for (const privateValue of ['a'.repeat(32), 'PRIVATE_DATA', 'PRIVATE_WARNING', 'spend_summary', '99999']) assert.ok(!text.includes(privateValue))
    await nav(page, 'Главная'); await nav(page, 'Ассистент')
    assert.equal(await page.locator('.assistant-message.assistant div').innerText(), answer)
    await input(page).fill('Следующий отдельный вопрос')
    await send(page).click()
    await page.waitForFunction(() => document.querySelectorAll('.assistant-message.assistant').length === 2)
    assert.deepEqual(JSON.parse(questions(calls)[1].body), { message: 'Следующий отдельный вопрос', history: [{ role: 'user', content: 'Сколько я потратил?' }, { role: 'assistant', content: answer }] })
    assert.equal(calls.filter(c => c.path === '/expenses').length, reads)
    const stored = await page.evaluate(() => ({ local: { ...localStorage }, session: { ...sessionStorage } }))
    assert.deepEqual(stored, { local: { qinndy_access_token: 'synthetic-token' }, session: {} })
    await page.reload(); await nav(page, 'Ассистент')
    assert.equal(await page.locator('.assistant-message').count(), 0)
  }, async () => { await waiting; return { status: 200, body: dto() } }, 1280)
  for (const [status, http, body, expected] of [
    ['CLARIFICATION_REQUIRED', 200, dto('CLARIFICATION_REQUIRED'), 'Уточните вопрос, пожалуйста.'],
    ['CLARIFICATION_REQUIRED prose', 200, dto('CLARIFICATION_REQUIRED', 'Укажите месяц EUR, пожалуйста.'), 'Укажите месяц EUR, пожалуйста.'],
    ['UNSUPPORTED', 200, dto('UNSUPPORTED'), 'Пока я не могу ответить на этот вопрос о расходах.'],
    ['PROVIDER_UNAVAILABLE', 503, dto('PROVIDER_UNAVAILABLE'), 'Ассистент временно недоступен. Попробуйте ещё раз.'],
    ['TOOL_ERROR', 503, dto('TOOL_ERROR'), 'Не удалось получить данные о расходах. Попробуйте ещё раз.'],
    ['INVALID_MODEL_OUTPUT', 502, dto('INVALID_MODEL_OUTPUT'), 'Не удалось обработать ответ. Попробуйте ещё раз.'],
    ['INVALID_INPUT', 422, { detail: 'PRIVATE_SCHEMA' }, 'Проверьте длину и текст вопроса. Попробуйте ещё раз.'],
    ['malformed', 200, { ...dto(), schema_version: 'bad' }, 'Сервер вернул некорректный ответ ассистента. Попробуйте ещё раз.'],
    ['403', 403, { detail: { code: 'CURRENCY_SELECTION_REQUIRED' } }, 'Выберите основную валюту в настройках аккаунта.'],
  ]) {
    await flow(async (page, calls) => {
      await nav(page, 'Ассистент'); await input(page).fill('Вопрос ' + status); await send(page).click()
      await page.locator('.assistant-page').getByText(expected, { exact: true }).waitFor()
      assert.equal(questions(calls).length, 1)
      assert.ok(!(await page.locator('.assistant-page').innerText()).includes('PRIVATE_SCHEMA'))
      assert.equal(await page.locator('input[type="file"]').count(), 0)
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      const bounds = await send(page).boundingBox()
      assert.ok(bounds && bounds.x >= 0 && bounds.x + bounds.width <= 393)
    }, async () => ({ status: http, body }))
  }
  await flow(async (page, calls) => {
    await nav(page, 'Ассистент'); await input(page).fill('Проверка соединения'); await send(page).click()
    await page.getByRole('alert').filter({ hasText: 'Не удалось отправить вопрос' }).waitFor()
    assert.equal(questions(calls).length, 1)
    assert.equal(await input(page).inputValue(), 'Проверка соединения')
  }, async () => ({ abort: true }))
  await flow(async (page, calls) => {
    await nav(page, 'Ассистент'); await input(page).fill('Проверка сессии'); await send(page).click()
    await page.getByRole('button', { name: 'Войти', exact: true }).waitFor()
    assert.equal(await page.getByRole('navigation').count(), 0)
    assert.equal(await page.evaluate(() => localStorage.getItem('qinndy_access_token')), null)
    assert.equal(questions(calls).length, 1)
  }, async () => ({ status: 401, body: {} }))
  for (const editing of [false, true]) {
    await flow(async (page, calls) => {
      await nav(page, 'Расходы')
      if (editing) await page.locator('.expense-open').click()
      else await page.getByRole('button', { name: 'Добавить расход', exact: true }).click()
      await page.getByLabel('Магазин / место').fill('Unsaved synthetic')
      let dialog = page.waitForEvent('dialog'), click = nav(page, 'Ассистент')
      await (await dialog).dismiss(); await click
      assert.equal(await page.getByLabel('Магазин / место').inputValue(), 'Unsaved synthetic')
      assert.equal(await page.getByRole('heading', { name: 'qinndy Assistant', exact: true }).isVisible(), false)
      dialog = page.waitForEvent('dialog'); click = nav(page, 'Ассистент')
      await (await dialog).accept(); await click
      await page.getByRole('heading', { name: 'qinndy Assistant', exact: true }).waitFor()
      assert.equal(questions(calls).length, 0)
    })
  }
  await flow(async (page, calls) => {
    await nav(page, 'Ассистент'); await input(page).fill('   ')
    assert.equal(await send(page).isDisabled(), true)
    await input(page).fill('я'.repeat(2049)); await send(page).click()
    await page.getByRole('alert').filter({ hasText: 'Вопрос слишком длинный' }).waitFor()
    assert.equal(questions(calls).length, 0)
  })
  let conversationCalls = 0
  await flow(async (page, calls) => {
    await nav(page, 'Ассистент')
    await input(page).fill('Сколько я потратил?'); await send(page).click()
    await page.locator('.assistant-message.assistant').waitFor()
    await input(page).fill('Неудачный вопрос'); await send(page).click()
    await page.getByText('Не удалось получить данные о расходах. Попробуйте ещё раз.', { exact: true }).waitFor()
    await input(page).fill('А в прошлом месяце?'); await send(page).click()
    await page.waitForFunction(() => document.querySelectorAll('.assistant-message.assistant').length === 3)
    assert.deepEqual(JSON.parse(questions(calls)[2].body), {
      message: 'А в прошлом месяце?',
      history: [{ role: 'user', content: 'Сколько я потратил?' }, { role: 'assistant', content: answer }],
    })
  }, async () => ++conversationCalls === 2 ? { status: 503, body: dto('TOOL_ERROR') } : { status: 200, body: dto() })
  console.log(`PASS: ${passed} isolated Assistant browser flows (navigation, chips, verbatim answer, exact request, duplicate lock, statuses, malformed, 401, add/edit guards, memory-only history, no side effects, narrow layout)`)
} finally { await browser.close() }
