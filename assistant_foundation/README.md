# Assistant foundation — audit and migration proposal

Not wired to production. No LLM, HTTP routes, write tools, ingestion or automatic migration.

## Current evidence

- `db.init_db`: expenses store user, date, company, category, REAL amount, filename/hash. No line items, quantity, currency or normalized product identity.
- `receipt_service.analyze_receipt`: OCR ReceiptLines → context → existing parser → ReceiptResult (merchant/category/total/date). Raw OCR exists transiently in ReceiptAnalysis.
- `api_receipt_lifecycle` prepare journal persists receipt/context/merchant lookup metadata, **not raw OCR or line items**. Pending journal is not a durable product ledger.
- `receipt_service.confirm_receipt` → db.add_expense + expense_feedback + merchant memory. Only whole-expense values are persisted.
- Experimental ReceiptItem retains raw_text/name/source_lines, optional quantity/unit, printed amount and gross/discount/net amounts, ambiguities. Confidence is heuristic, not calibrated OCR probability. Classifier separates product_type and nullable financial category; it does not normalize multilingual product identity. Experimental outputs are not saved with confirmed expenses.
- Unit price, package volume/weight, currency and normalization provenance are not consistently extracted. Missing prices and uncertain discounts in OCR make automatic financial aggregation unsafe. A matching total alone does not prove correct items.

## Proposed additive schema

`schema.sql` is an opt-in migration draft, NOT called from init_db. Products and reviewed multilingual aliases are reference data; no guessed aliases seeded. One expense has many items, unique ordinal. User ownership/merchant/date come from the parent expense (no duplicated user identity that can drift). Every query joins that parent with user_id. Retain raw_text, original_name, normalized_name independently; store source line references and ambiguity/version provenance. Nullable Decimal TEXT amounts/quantities avoid binary float for new data. Discounts are signed; ingestion must enforce net=gross+confirmed_discount exactly once. Receipt-wide adjustments must not be allocated to items without evidence. Coverage distinguishes partial/complete/unreliable.

Unknown financial category is NULL, not `other`. Package size and purchase quantity have independent units. Explicit unit-price basis is needed to compare prices; never derive liters from a count. Indexes cover product→expense and owner/date; small-MVP text substring search runs on scoped rows. For scale add indexed normalized identities/FTS with ownership joins, pagination and bounded query ranges before exposing tools.

## Safe application (separate next task)

1. Backup DB with SQLite backup API, verify restore on a copy.
2. Enable foreign_keys, execute schema on copy in a single explicit transaction; inspect foreign_key_check, existing row counts and production regression tests. DDL is additive and repeatable.
3. Do not backfill from gold, pending metadata or guessed values. Design a versioned extraction snapshot writer and human verification first. Never label existing expenses complete by default.
4. Review writer validation (Decimal finite, units/currency, canonical financial IDs, source coverage, discount links, provenance). Agree retention and deletion of evidence.
5. Only after approval apply the migration and ingestion in a separate change. Rollback before ingestion: remove only new tables/indexes; after ingestion preserve/export new data first.

## Read-only boundary

`AssistantReader(path, authenticated_user_id)` is an internal server service, not an authentication mechanism. Future adapter must obtain identity exclusively from existing `api_auth.get_current_user_id`; never accept user_id/path/SQL from model arguments. No route is installed now. SQLite uses mode=ro + query_only; no init_db/import with startup writes. Public methods take period/filter/product query only; `_read` is private and must never be exposed as a tool.

Periods are [start,end); signed totals/averages/comparison computed in backend Decimal. Legacy REAL precision cannot be retroactively recovered, and legacy currency is explicitly unknown. Product summaries separate identity/currency/unit; unnormalized items remain separate, unreliable items excluded, missing amounts/counts explicit. Price history includes only explicit reliable unit prices with known currency/basis. Mixed units or package variants require further user-visible comparison rules; current method returns evidence, not a 'cheapest' assertion. No item rows != zero consumption: status and coverage must accompany any answer.

## Next step

Review storage and normalization contract, then implement/test a separate snapshot writer on temporary DBs. Establish reliable item coverage and reviewed aliases (leche/llet/milk/молоко) before production ingestion. Add bounded authenticated tool adapters only afterward. LLM integration remains out of scope.
