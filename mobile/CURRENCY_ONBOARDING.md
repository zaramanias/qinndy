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

## Dashboard and analytics currency policy

Expense.currency is the sole per-expense authority. Monthly totals, averages,
category percentages and rankings include only known expenses when the month
has exactly one known currency. UNKNOWN entries are excluded with a visible
count notice; operation counts still include all rows. Empty/UNKNOWN-only
months have no monetary total (displayed as a dash), never an inferred EUR zero.

Multiple known currencies suppress monetary totals, categories and ranking,
with an explicit mixed-currency notice. Each month is evaluated independently.
Individual and largest-expense rows use their own snapshot; UNKNOWN is a dash.
The shared formatter displays numeric amount plus currency code; no FX exists.

## Remaining follow-up

Assistant currency integration, the backend money-endpoint onboarding gate,
and web/Streamlit formatting remain separate work. A future UI could offer
explicit currency selection or separate totals for mixed months; beta safely
abstains. No exchange rates, locale currency inference or expense backfill.
