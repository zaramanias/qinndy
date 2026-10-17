# Account currency onboarding

Login and token restoration read `/auth/me`. The mandatory picker blocks the
ExpensesScreen whenever currency is absent or selection is required, including
legacy accounts with `currency_change_allowed=false`. Missing account fields
default to selection required when currency is absent and changes disallowed.
Malformed typed fields fail closed. No device-level completion flag is stored.

The picker sends only currency to authenticated PUT `/account/currency`. It
uses the returned account DTO, requires a non-null currency with selection no
longer required, and checks account identity. Failed saves remain retryable;
duplicate submits and mandatory back navigation are blocked. Profile currency
changes use the same picker, only when the backend says changes are allowed.
The backend still arbitrates races with new expenses (409).

Individual home/history expense rows use their own nullable currency snapshot.
A dash means no proven currency; account currency is never assigned to legacy
rows for display. Existing numeric grouping/decimal formatting is preserved.

## Required follow-up outside this stage

The dashboard totals and category summaries still use hardcoded EUR formatting
and do not yet partition expenses by currency, including unknown legacy rows:

- `lib/widgets/home_dashboard.dart`: HomeSummary / homeMoney aggregate display.
- `lib/screens/analytics_screen.dart`: aggregate totals.
- `lib/widgets/category_distribution.dart`: category aggregates.
- `lib/widgets/largest_expenses_summary.dart`: legacy EUR largest-expense display.
- `lib/analytics/expense_analytics.dart`: currency-unaware aggregation and EUR formatter.

These must be reviewed separately before claiming complete multi-currency UI
support. Assistant currency integration and a backend money-endpoint onboarding
gate are separate work. No FX conversions or expense backfill are performed.
