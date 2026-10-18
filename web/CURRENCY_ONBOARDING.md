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

## Remaining currency display blockers (unchanged in this stage)

- `src/data/homeData.ts`: money() hardcodes EUR; home aggregation ignores currency.
- `src/pages/HomePage.tsx`: totals/average/categories/recent amounts use money().
- `src/pages/AnalyticsPage.tsx`: totals/categories/largest use money().
- `src/pages/ExpensesPage.tsx`: history and filtered total use money().
- `src/pages/AddExpensePage.tsx`: validation text labels amounts in EUR.
- `src/App.tsx`: pending receipt summary hardcodes the euro symbol.
- `src/api/expenses.ts`: Expense DTO does not expose nullable currency/source.
- `src/data/expenseAnalytics.ts`: aggregation does not partition currencies.

No new currency fallback is added; legacy records are never relabelled here.
These display/aggregation paths need separate currency-aware work. Streamlit
still has no selection UI and direct DB insert paths. Backend gate, error-code
recovery for older clients and rollout policy remain separate work; this change
does not authorize production activation or enforce the backend gate.
