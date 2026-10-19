# Web account currency onboarding

Login and restored sessions both read `/auth/me`. Session withholds the entire
authenticated app until primary_currency is non-null and
currency_selection_required is false. Missing old-backend fields fail closed
to mandatory selection, without inferring EUR. Nothing stores onboarding_done.

The standalone view uses existing auth components, exact 24 backend codes, an
empty initial selection, explicit confirmation, progress, retry and a submit
lock. First selection ignores currency_change_allowed. Logout remains available
while idle. Browser navigation cannot mount the app around this Session gate.

PUT `/account/currency` uses the existing Bearer fetch stack. The returned DTO
is accepted only for the same account and the token used to load that account.
Session changes before/during save do not open the money UI; storage changes
trigger account restoration. A saved account skips onboarding on another
login/session. Profile shows currency and offers changes only when backend DTO
allows them. Optional changes use the same view with cancellation; server errors
(including a 409 expense-creation race) keep existing account state.

## Checks

Existing Node assert/TypeScript check pattern (no new dependencies):

```sh
node checks/accountCurrency.mjs
npm run build
npm run lint
```

Browser checks exercise actual UI against an intercepted synthetic API. Start
Vite on localhost and use an already available Playwright installation/browser;
the checks do not install packages or contact the real API.

```sh
npm run dev -- --host 127.0.0.1 --port 5179 --strictPort
# In another terminal, provide existing local tools as needed:
QINNDY_PLAYWRIGHT_MODULE=/path/to/playwright/index.mjs \
QINNDY_BROWSER_EXECUTABLE=/path/to/chrome \
node checks/currencyOnboarding.browser.mjs
```

## Currency-aware expense rendering

Expense GET/create/PATCH share strict parseExpense(): missing nullable currency
and source fields become null; unsupported codes reject the DTO through the
existing error flow. The picker whitelist is reused. Account currency never
labels persisted legacy data.

expenseAnalytics.ts provides one currencySummary() used by monthly analytics
and filtered history. One known code includes only rows of that currency in
total, average, categories, shares and ranking. UNKNOWN entries are excluded
with a visible count; operation count still includes them. Multiple known codes
disable combined monetary results and rankings with an explicit notice. Empty
and UNKNOWN-only have null total/average, with distinct empty/unknown messages.
Finite checks retain fail-closed behavior for numeric overflow. No FX.

The shared money(amount, currency) formatter uses codes: 12,50 GBP; an individual
UNKNOWN is 12,50 —. A null aggregate is —. Home's previous month is evaluated
independently. Recent/history rows retain their own codes even for mixed sets.
Edit labels use the persisted row currency. Only NEW form labels use account
currency; create/PATCH payloads do not send currency/source.

Web beta is a dashboard only: receipt capture, upload, preparation, pending
restoration and confirmation are mobile-only. Web does not call receipt lifecycle
endpoints. Manual Add Expense and read-only access to a saved expense receipt
image remain available.

Additional checks:

```sh
node checks/expenseAnalytics.mjs
node checks/currencyRendering.mjs
# With local Vite and existing browser tools as above:
node checks/currencyRendering.browser.mjs
```

The former hardcoded euro display paths in homeData, HomePage, AnalyticsPage,
ExpensesPage and AddExpensePage are replaced. The euro
symbol remains only in the EUR option's display name in auth/currencies.ts.

## Remaining rollout boundaries

Streamlit still has no selection UI and direct DB insert paths. Backend gate,
error-code recovery for older clients and rollout policy remain separate work.
This change does not authorize production activation or enforce a backend gate.
Legacy currencies cannot be reconstructed from current account preferences.
