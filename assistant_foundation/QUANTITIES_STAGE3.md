# Quantity/trust foundation (stage 3)

Package grammar supports decimal sizes with dot/comma, case-insensitive L/ML/KG/G,
optional whitespace and explicit N x size packs (also ×). Multiple sizes, nested
multipacks, nonpositive sizes and bare numbers do not produce trusted volume.
No missing purchase quantity is replaced by one.

Parsed evidence lives in additive assistant_item_quantities, versioned JSON linked
to item projection. Full evidence also retained in assistant_parse_runs. Reprocessing
rebuilds projection while immutable original source and historic runs remain.

Purchase quantity in pcs means purchased sale units, NOT individual contents of a
multipack. package_quantity exists only for explicit multipack + known purchase
count; contained_units = purchase count * pack count. Single 1L label alone does
not prove one purchased pack. kg/g/l/ml purchases are separate physical quantities.
Volume normalized to L and weight to kg with Decimal. Unit price is per purchase
unit; normalized prices use known paired spend and physical quantity only.

Trust is per field (purchase_quantity/package/line_total/currency). parse's
trusted_fields is INTERNAL evidence supplied by a future reviewed/validated writer,
not a user/LLM argument or confidence inferred from financial reconciliation.
Current confirmation writer supplies no confirmed fields: it preserves candidates
but does not authorize aggregates. No verification API/UI is introduced here.

Search/occurrence is evidence discovery, not proof of a specific normalized product.
product_quantities returns receipt coverage from products plus per-capability
included/missing item counts and included receipt counts. Rates are grouped by
currency and only use rows eligible for both numerator and denominator. Never use
all spend divided by the volume-known subset. Unknown totals are empty maps, not
zero. Product variants and brands must be filtered/reviewed before any cheapest
claim; no universal cross-product equivalence is inferred.

Examples with confirmed package and purchase count=1 pcs:
- LECHE 1L: 1 purchased sale unit, 1 L; no explicit multipack count.
- LECHE 6x1L: 1 purchased sale unit/pack, 6 contents, 6 L, one occurrence.
Without purchase count both labels yield size candidates but no purchased volume.
Known EUR line total without package size permits spend but no EUR/L.

Validation: fresh SQLite backup in diagnostics/assistant_quantities_migration;
schema applied twice, 125 expenses identical, integrity ok, no FK violations.
Working DB untouched. 77 targeted tests + 39 subtests passed; two pre-existing
deprecation warnings. No full suite, backfill, LLM, API/UI/env changes or commit.

Schema is ready for separately authorized deployment as candidate storage.
Trust population still requires an explicit verification/validation stage; this
is not yet permission to answer complete real-user product consumption questions.
