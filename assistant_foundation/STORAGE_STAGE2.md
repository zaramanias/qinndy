# Stage 2

Migration checked twice on diagnostics/assistant_migration/migration.sqlite, created by SQLite backup from before.sqlite. 125 expense records byte-for-value unchanged, integrity ok, no FK violations. Working DB not migrated. Backups contain personal data: keep local, do not commit/publish.

New flow: analyze_receipt captures original grouped OCR lines + raw OCR text; API pending journal preserves this internal snapshot across restarts. Streamlit passes the same snapshot without UI changes. Confirmation passes evidence to db.add_expense; writer participates in its existing transaction, including expense/feedback. Failure rolls back all DB writes. Existing API journal recovery/replay handles duplicate confirmation unchanged. Merchant memory remains the existing post-commit step. No external API response changes.

Writer activates only when assistant_receipt_sources exists (explicit migration). Legacy/pending receipts without evidence still save as before, with no invented item rows. Production DB without schema does not write items. Apply full schema atomically, not a partial subset.

RAW: immutable original full OCR source JSON + SHA256. PARSED: versioned entire extraction JSON including adjustments, source references, original printed amount, financial diagnostics. Current item projection contains raw_text, parsed name, optional quantity/unit, gross/discount/net, classification and heuristic confidence. NORMALIZED: only exact reviewed alias match, no seeded or fuzzy normalization. Reprocessing is internal, caller-owned transaction, ownership checked, original source never replaced, historical parse runs retained. Projection IDs are not stable across reprocessing; source line refs and original snapshot are authoritative. Change VERSION whenever extraction/classifier/normalization semantics change.

Known weight appears in quantity + kg/g; it is not package_size. Unit price, package volume/weight and currency stay NULL because the extractor does not expose sufficient explicit evidence. Normalized products remain NULL without reviewed aliases. All new rows reliable=0 and coverage=partial: experimental extraction is not verified simply because totals match. Human-verification workflow remains a next step before product spending answers.

Backfill: old expenses have merchant/date/total/file/hash, not durable OCR lines. Old pending snapshots also lacked OCR source. Images still present could be re-OCRed in an explicit future backfill, producing new evidence/version rather than claiming recovery of old OCR. Missing images + absent source snapshots cannot reconstruct original item names, quantities or prices. Do not use evaluation gold as runtime data. No backfill executed.

Ready for separately authorized schema deployment after backup/security review. Reliable Assistant aggregation and automatic verified coverage are NOT ready: currency/unit extraction and human verification still required. LLM not connected.
