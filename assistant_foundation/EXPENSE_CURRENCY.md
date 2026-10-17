# Expense Assistant currency

Authenticated route: `/assistant/expenses` -> ExpenseAssistant ->
ExpenseToolDispatcher -> ExpenseCalculations -> owner-scoped read-only
EvidenceReader. The reader uses persisted expense currency/source snapshots,
never current account settings, OCR currency or a global environment fallback.
Pre-snapshot schemas remain readable as UNKNOWN without any migration.

A valid ACCOUNT_PRIMARY snapshot is APPLICATION_RECORD, not VERIFIED. Its
currency_source stays ACCOUNT_PRIMARY in totals, rankings, comparisons and
list denominations. Missing/untrusted snapshots remain UNKNOWN.

Known currencies have separate totals, rankings and group totals, never a
grand total. UNKNOWN rows count as expenses but are excluded from monetary
calculations. Coverage exposes unknown_expense_currency exclusions and
UNKNOWN_CURRENCY_EXCLUDED warnings; answers disclose the count. UNKNOWN-only
answers give no monetary total. Lists can display individual nominal amounts
with explicit unknown currency wording. No expense rows are changed.

Comparisons require matching known currency sets (or an actually empty period)
and no monetary exclusions. Otherwise changes is empty and
CURRENCY_PERIODS_NOT_COMPARABLE explains abstention. Matching mixed periods
compare each currency independently. UNKNOWN exclusion counts are per period.
A zero base is reported without an invented percentage.

The existing expense-assistant-v1 envelope and coverage/warnings are reused;
Flutter renders the backend answer without financial arithmetic. Rendering
uses currency codes, including EUR, rather than a hardcoded euro symbol.

Item VERIFIED currency remains independent from expense account snapshots.
The original denomination fallback remains for isolated item/legacy consumers;
expense_denomination disables it even if QINNDY_DEFAULT_CURRENCY is configured
or malformed. No global env is changed per request.

Remaining scope: no FX, no recovery of currency for legacy NULL records, no
backend onboarding gate, and no web/Streamlit currency integration. Production
activation and migrations are separate, explicitly authorized work.
