# Field verification: pilot rules v1

Uses existing extractor medium/low heuristic, item ambiguities, source lines,
finance_reasons, explicit discount references, financial residual and warnings.
No invented probability. 'verified' means the stated deterministic checks passed,
NOT proof against OCR reading a wrong digit. Receipt confirmation is not item approval.

Auto-verified candidates: structurally unambiguous name; explicit positive purchase
quantity without conflicting quantity warning; unique package grammar; net with no
item financial errors, excess or receipt-wide adjustment; printed EUR without
conflicting currency; explicit unit price whose quantity product rounds to gross.
Volume/weight require verified quantity and package or explicit physical units.
A partial receipt does not block locally consistent items. Exact total match alone
never authorizes fields. Unlinked discounts block net assignment; explicitly linked
item discounts use extractor net once; receipt adjustments stay unallocated.
Normalized identity requires an exact reviewed alias. No new aliases seeded.

Field statuses: unknown/extracted/verified/ambiguous/user-corrected, with reasons.
Trusted internal corrections carry provenance and take precedence; no public input,
UI, persistence editor or fake consent implemented. Package edits are deliberately
rejected pending structured correction design. Derived physical fields are recalculated.
All candidates and checks stored in current quantities JSON and versioned parse run;
immutable source remains unchanged. Legacy reliable stays false; new Assistant
product_quantities uses capability eligibility and reports coverage. Legacy summary
methods remain conservatively unavailable for these new rows.

## Local photo diagnostic

From repository root, using the existing OCR environment:

    QINNDY_OCR_ENGINE=apple python3 -m assistant_foundation.diagnose /absolute/path/receipt.jpg > /tmp/receipt-verification.json

Uses existing OCR selector, parser with merchant online lookup disabled, extractor
and identical verification as writer. No receipt_service prepare/confirm, no DB or
Merchant Memory. JSON includes raw, name, quantities, package, financials, signals,
verification, eligibility and reasons. Apple mode is local; other OCR engines may
need model downloads, so use installed Apple for this pilot.

Run individually for 10–20 varied images and manually compare against photographs:
prices, explicit purchase counts, packs, discounts, partial/misread rows. Record false
verified fields and missing coverage, not only total reconciliation. Do not publish
personal receipt JSON. No real-photo quality claim made in this stage.

Migration unchanged (JSON accommodates new checks); tested twice on fresh backup:
125 expenses unchanged, integrity ok, zero FK violations. Working DB untouched.
88 targeted tests + 39 subtests passed, two dependency deprecations. Ready for pilot
photo review, not an assertion of production accuracy or permission to migrate.
