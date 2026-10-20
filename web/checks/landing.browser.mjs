import assert from 'node:assert/strict'
const { chromium } = await import(process.env.QINNDY_PLAYWRIGHT_MODULE || 'playwright')
const browser = await chromium.launch({ headless: true, ...(process.env.QINNDY_BROWSER_EXECUTABLE ? { executablePath: process.env.QINNDY_BROWSER_EXECUTABLE } : {}) })
const origin = process.env.QINNDY_WEB_CHECK_ORIGIN || 'http://127.0.0.1:5179'
const account = { id: 1, name: 'Synthetic', email: 'synthetic@example.test', primary_currency: 'EUR', currency_selection_required: false, currency_change_allowed: false }
const landing = page => page.getByRole('heading', { name: 'Понимайте, куда уходят деньги.', exact: true })
const login = page => page.getByRole('heading', { name: 'Войти', exact: true })
const dashboard = page => page.getByRole('navigation', { name: 'Основная навигация' })
const enter = page => page.locator('.landing-header').getByRole('button', { name: 'Войти', exact: true }).click()
const register = page => page.locator('.landing-header').getByRole('button', { name: 'Создать аккаунт', exact: true }).click()
let passed = 0
async function flow(options, check) {
  const { token = null, me = account, meStatus = 200, logoutStatus = 200, width = 393, override } = options
  const context = await browser.newContext({ viewport: { width, height: 852 } })
  await context.addInitScript(token => {
    if (token) localStorage.setItem('qinndy_access_token', token)
    window.__landingSeen = false
    new MutationObserver(() => { if (document.querySelector('.landing-page')) window.__landingSeen = true }).observe(document, { childList: true, subtree: true })
  }, token)
  const calls = [], errors = []
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url())
    if (url.origin === origin) return route.continue()
    if (url.origin !== 'http://127.0.0.1:8000') return route.abort()
    calls.push({ path: url.pathname, method: request.method(), body: request.postDataJSON(), headers: request.headers() })
    let status = 200, body = {}
    if (url.pathname === '/auth/me') {
      if (meStatus === 'network') return route.abort()
      status = meStatus; body = meStatus === 200 ? me : { detail: 'Synthetic error' }
    } else if (url.pathname === '/expenses') body = []
    else if (url.pathname === '/auth/login') body = { access_token: 'synthetic-token', token_type: 'bearer', expires_in: 86400 }
    else if (url.pathname === '/auth/logout') { status = logoutStatus; body = { status: 'ok' } }
    else if (url.pathname.endsWith('/start')) body = { challenge_id: 'synthetic-challenge', expires_in: 900, resend_after: 60 }
    else if (url.pathname.endsWith('/verify')) body = { status: 'ok' }
    if (override) await override(url.pathname)
    await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body), headers: { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' } })
  })
  const page = await context.newPage(); page.setDefaultTimeout(7000)
  page.on('pageerror', error => errors.push(error.message))
  try {
    await page.goto(origin); await check(page, calls)
    assert.deepEqual(errors, [])
    assert.equal(calls.filter(c => c.path.startsWith('/receipts') || c.path.startsWith('/assistant')).length, 0)
    passed++
  } finally { await context.close() }
}
try {
  for (const width of [393, 1280]) {
    await flow({ width }, async (page, calls) => {
      await landing(page).waitFor()
      assert.equal(await login(page).count(), 0)
      assert.equal(calls.length, 0, 'Public preview must not call API')
      assert.equal(await page.getByRole('banner').count(), 1)
      assert.equal(await page.getByRole('main').count(), 1)
      assert.equal(await page.getByRole('contentinfo').count(), 1)
      assert.equal(await page.getByRole('heading', { level: 1 }).count(), 1)
      assert.equal(await page.getByRole('img', { name: 'qinndy', exact: true }).count(), 1)
      const preview = page.locator('.landing-preview')
      assert.doesNotMatch(await page.locator('.landing-page').innerText(), /вымышлен|пример интерфейса|пример данных|demo|mockup/iu)
      assert.equal(await preview.locator('.landing-preview-summary strong').innerText(), '1 284,30 €')
      assert.ok((await preview.innerText()).includes('27 операций в этом месяце'))
      assert.deepEqual(await page.locator('.landing-story .landing-demo-categories dd').allTextContents(), ['412,80 €', '236,50 €', '89,20 €'])
      assert.deepEqual(await preview.locator('.landing-recent-list dt > span:last-child').evaluateAll(rows => rows.map(el => el.firstChild.textContent)), ['Mercado Verde', 'ALDI', 'Café Norte', 'Metro'])
      assert.ok((await page.locator('.landing-assistant-story .landing-assistant-preview').innerText()).includes('В этом месяце вы потратили 1284,30 EUR.'))
      assert.deepEqual(await preview.locator('.landing-recent-list dd').allTextContents(), ['47,63 €', '21,48 €', '8,90 €', '3,20 €'])
      assert.ok((await preview.innerText()).includes('Добрый вечер, Alex'))
      assert.ok((await preview.innerText()).includes('1 096,40 €'))
      assert.equal(await preview.getByRole('button').count(), 0, 'Mockup controls are static, not real app actions')
      const primary = page.locator('.landing-header .landing-primary')
      assert.equal(await primary.evaluate(el => getComputedStyle(el).backgroundColor), await page.evaluate(() => {
        const probe = document.createElement('span'); probe.style.color = 'var(--color-primary)'; document.body.append(probe)
        const color = getComputedStyle(probe).color; probe.remove(); return color
      }))
      assert.ok(await preview.locator('.landing-preview-summary').evaluate(el => getComputedStyle(el).backgroundImage.includes('linear-gradient')))
      const phoneBounds = await preview.locator('.landing-phone').boundingBox()
      assert.ok(phoneBounds && phoneBounds.x >= 0 && phoneBounds.x + phoneBounds.width <= width)
      const phone = preview.locator('.landing-phone')
      if (width === 393) {
        assert.ok(phoneBounds.width >= width - 40, 'Mobile app UI uses almost the full content width')
        assert.equal(await phone.evaluate(el => getComputedStyle(el).borderTopWidth), '0px')
        assert.equal(await preview.locator('.landing-phone-island').isVisible(), false)
        assert.equal(await preview.locator('.landing-phone-status').isVisible(), false)
        assert.equal(await preview.locator('.landing-mobile-assistant').isVisible(), true)
        assert.ok(await preview.locator('.landing-mobile-assistant .landing-chat-answer').evaluate(el => parseFloat(getComputedStyle(el).fontSize) >= 16))
      } else {
        assert.ok(phoneBounds.width >= 330 && phoneBounds.width <= 360)
        assert.ok(phoneBounds.height >= 680 && phoneBounds.height <= 740)
        assert.ok(phoneBounds.height / phoneBounds.width > 2.1 && phoneBounds.height / phoneBounds.width < 2.2)
        assert.equal(await preview.locator('.landing-hero-detail').isVisible(), true)
        assert.ok(await preview.locator('.landing-home-content').evaluate(el => getComputedStyle(el).overflow === 'hidden' && el.scrollHeight > el.clientHeight))
        const contentBounds = await preview.locator('.landing-home-content').boundingBox()
        const topCategoryBounds = await phone.locator('.landing-top').boundingBox()
        const latestHeadingBounds = await phone.locator('.landing-recent-title').boundingBox()
        assert.ok(topCategoryBounds.y + topCategoryBounds.height <= contentBounds.y + contentBounds.height, 'Top category fits inside the cropped phone viewport')
        assert.ok(latestHeadingBounds.y < contentBounds.y + contentBounds.height, 'Latest expenses begin inside the viewport')
        const webBounds = await page.locator('.landing-browser').boundingBox()
        assert.ok(webBounds && webBounds.width >= 900 && webBounds.width <= 1050)
      }
      assert.ok(await phone.locator('.landing-phone-greeting').evaluate(el => parseFloat(getComputedStyle(el).fontSize) >= 22))
      assert.equal(await page.locator('.landing-browser').getByRole('button').count(), 0)
      assert.equal(await page.locator('.landing-browser .landing-preview-summary strong').innerText(), '1 284,30 €')
      assert.equal(await page.locator('.landing-browser .landing-recent-list > div').count(), 4)
      assert.equal(await page.locator('input[type=file], [capture]').count(), 0)
      await page.keyboard.press('Tab')
      assert.equal(await page.locator(':focus').innerText(), 'Войти')
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      for (const selector of ['.landing-header', '.landing-hero-copy', '.landing-final']) {
        const buttons = page.locator(selector).getByRole('button')
        for (const button of await buttons.all()) {
          await button.scrollIntoViewIfNeeded()
          const bounds = await button.boundingBox()
          assert.ok(bounds && bounds.x >= 0 && bounds.x + bounds.width <= width && bounds.y >= 0 && bounds.y + bounds.height <= 852)
        }
      }
      if (process.env.QINNDY_LANDING_SCREENSHOTS) {
        await page.evaluate(() => scrollTo(0, 0))
        await page.screenshot({ path: `/private/tmp/qinndy-landing-${width}.png`, fullPage: true })
      }
      assert.equal(calls.length, 0)
    })
  }
  await flow({}, async (page, calls) => {
    await page.goto(origin + '?auth-demo&view=register')
    await page.getByRole('heading', { name: 'Создать аккаунт', exact: true }).waitFor()
    assert.equal(await page.locator('.landing-page').count(), 0)
    await page.getByRole('button', { name: 'Вернуться ко входу', exact: true }).click()
    await login(page).waitFor()
    assert.equal(await page.locator('.landing-page').count(), 0)
    assert.equal(calls.length, 0)
  })
  await flow({}, async (page, calls) => {
    await landing(page).waitFor(); await enter(page); await login(page).waitFor()
    await page.getByRole('button', { name: '← На главную', exact: true }).click(); await landing(page).waitFor()
    await register(page); await page.getByRole('heading', { name: 'Создать аккаунт', exact: true }).waitFor()
    await page.getByRole('button', { name: 'Назад', exact: true }).click(); await landing(page).waitFor()
    await enter(page); await page.getByRole('button', { name: 'Забыли пароль?', exact: true }).click()
    await page.getByRole('heading', { name: 'Восстановление пароля', exact: true }).waitFor()
    await page.getByRole('button', { name: 'Назад', exact: true }).click(); await login(page).waitFor()
    assert.equal(calls.length, 0)
  })
  for (const registration of [true, false]) {
    let release
    const waiting = new Promise(resolve => { release = resolve })
    const prefix = registration ? '/auth/register' : '/auth/password-reset'
    await flow({ override: async path => { if (path === prefix + '/start') await waiting } }, async (page, calls) => {
      await landing(page).waitFor()
      if (registration) await register(page)
      else { await enter(page); await page.getByRole('button', { name: 'Забыли пароль?', exact: true }).click() }
      await page.getByLabel('Email', { exact: true }).fill('synthetic@example.test')
      await page.getByRole('button', { name: 'Получить код', exact: true }).click()
      await page.getByRole('button', { name: 'Отправляем код…', exact: true }).waitFor()
      assert.equal(await page.getByRole('button', { name: 'Назад', exact: true }).isDisabled(), true)
      release()
      await page.getByLabel('Код подтверждения', { exact: true }).fill('123456')
      if (registration) await page.getByLabel('Имя', { exact: true }).fill('Synthetic')
      await page.getByLabel(registration ? 'Пароль' : 'Новый пароль', { exact: true }).fill('synthetic-password')
      await page.getByLabel('Подтверждение пароля', { exact: true }).fill('synthetic-password')
      await page.getByRole('button', { name: registration ? 'Создать аккаунт' : 'Сменить пароль', exact: true }).click()
      await login(page).waitFor()
      await page.getByText(registration ? 'Аккаунт создан. Теперь войдите.' : 'Пароль изменён. Войдите с новым паролем.', { exact: true }).waitFor()
      assert.equal(await page.getByLabel('Email', { exact: true }).inputValue(), 'synthetic@example.test')
      const verification = calls.find(c => c.path === prefix + '/verify')
      assert.equal(verification.body.challenge_id, 'synthetic-challenge')
      assert.equal(calls.filter(c => c.path === '/auth/login' || c.path === '/auth/me' || c.path === '/expenses').length, 0)
    })
  }
  await flow({ token: 'synthetic-token' }, async (page, calls) => {
    await dashboard(page).waitFor()
    assert.equal(calls.filter(c => c.path === '/auth/me').length >= 1, true)
    assert.equal(await page.locator('.landing-page').count(), 0)
    assert.equal(await page.evaluate(() => window.__landingSeen), false, 'No landing flash during restoration')
  })
  await flow({ token: 'synthetic-token', me: { ...account, primary_currency: null, currency_selection_required: true } }, async (page, calls) => {
    await page.getByRole('heading', { name: 'Выберите основную валюту', exact: true }).waitFor()
    assert.equal(await dashboard(page).count(), 0)
    assert.equal(await page.evaluate(() => window.__landingSeen), false)
    assert.equal(calls.filter(c => c.path === '/expenses').length, 0)
  })
  await flow({ token: 'expired-token', meStatus: 401 }, async page => {
    await login(page).waitFor()
    assert.equal(await page.evaluate(() => localStorage.getItem('qinndy_access_token')), null)
    assert.equal(await page.evaluate(() => window.__landingSeen), false)
  })
  for (const meStatus of [503, 'network']) {
    await flow({ token: 'synthetic-token', meStatus }, async (page, calls) => {
      await page.getByText('Не удалось подключиться', { exact: true }).waitFor()
      assert.equal(await page.evaluate(() => localStorage.getItem('qinndy_access_token')), 'synthetic-token')
      assert.equal(await page.evaluate(() => window.__landingSeen), false)
      const before = calls.filter(c => c.path === '/auth/me').length
      await page.getByRole('button', { name: 'Повторить', exact: true }).click()
      await page.getByText('Не удалось подключиться', { exact: true }).waitFor()
      assert.ok(calls.filter(c => c.path === '/auth/me').length > before)
    })
  }
  for (const logoutStatus of [200, 503]) {
    await flow({ token: 'synthetic-token', logoutStatus }, async page => {
      await dashboard(page).waitFor(); await page.getByRole('button', { name: 'Меню пользователя', exact: true }).click()
      await page.getByRole('button', { name: 'Выйти', exact: true }).click()
      if (logoutStatus === 200) {
        await landing(page).waitFor()
        assert.equal(await page.evaluate(() => localStorage.getItem('qinndy_access_token')), null)
        assert.equal(await dashboard(page).count(), 0)
      } else {
        await page.locator('.auth-session-notice').waitFor()
        assert.equal(await dashboard(page).isVisible(), true)
        assert.equal(await page.evaluate(() => localStorage.getItem('qinndy_access_token')), 'synthetic-token')
        assert.equal(await page.evaluate(() => window.__landingSeen), false)
      }
    })
  }
  let releaseLogin
  const loginPending = new Promise(resolve => { releaseLogin = resolve })
  await flow({ override: async path => { if (path === '/auth/login') await loginPending } }, async page => {
    await landing(page).waitFor(); await enter(page)
    await page.getByLabel('Email', { exact: true }).fill('synthetic@example.test')
    await page.getByLabel('Пароль', { exact: true }).fill('synthetic-password')
    await page.getByRole('button', { name: 'Войти', exact: true }).click()
    await page.getByRole('button', { name: 'Входим…', exact: true }).waitFor()
    assert.equal(await page.getByRole('button', { name: '← На главную', exact: true }).isDisabled(), true)
    releaseLogin(); await dashboard(page).waitFor()
    assert.equal(await page.locator('.landing-page').count(), 0)
  })
  console.log(`PASS: ${passed} synthetic landing/auth flows (public no-API preview, CTA/back, full registration/reset, busy forms, restore/no-flash, currency gate, expired token, retry, logout, layout/accessibility)`)
} finally { await browser.close() }
