-- Opt-in only. Apply to a backed-up copy first; never invoked by app startup.
CREATE TABLE IF NOT EXISTS assistant_products (
 id INTEGER PRIMARY KEY, canonical_name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assistant_product_aliases (
 alias_key TEXT PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES assistant_products(id),
 language TEXT, provenance TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assistant_receipt_items (
 id INTEGER PRIMARY KEY,
 expense_id INTEGER NOT NULL REFERENCES expenses(id) ON DELETE CASCADE,
 ordinal INTEGER NOT NULL,
 raw_text TEXT NOT NULL,
 original_name TEXT,
 normalized_name TEXT,
 product_id INTEGER REFERENCES assistant_products(id),
 quantity TEXT, quantity_unit TEXT,
 package_size TEXT, package_unit TEXT,
 unit_price TEXT, unit_price_basis TEXT,
 gross_amount TEXT, discount_amount TEXT, net_amount TEXT,
 currency TEXT,
 product_type TEXT, category_id TEXT,
 confidence TEXT, normalization_source TEXT,
 source_lines_json TEXT NOT NULL DEFAULT '[]',
 ambiguities_json TEXT NOT NULL DEFAULT '[]',
 reliable INTEGER NOT NULL DEFAULT 0 CHECK(reliable IN (0,1)),
 extractor_version TEXT NOT NULL,
 UNIQUE(expense_id, ordinal)
);
CREATE TABLE IF NOT EXISTS assistant_receipt_coverage (
 expense_id INTEGER PRIMARY KEY REFERENCES expenses(id) ON DELETE CASCADE,
 status TEXT NOT NULL CHECK(status IN ('partial','complete','unreliable')),
 source_hash TEXT NOT NULL, extractor_version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS assistant_items_product ON assistant_receipt_items(product_id,expense_id);
CREATE INDEX IF NOT EXISTS assistant_expenses_period ON expenses(user_id,date,id);
CREATE TABLE IF NOT EXISTS assistant_receipt_sources (
 expense_id INTEGER PRIMARY KEY REFERENCES expenses(id) ON DELETE CASCADE,
 source_json TEXT NOT NULL, source_hash TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TRIGGER IF NOT EXISTS assistant_source_immutable BEFORE UPDATE ON assistant_receipt_sources
 BEGIN SELECT RAISE(ABORT, 'Receipt RAW is immutable'); END;
CREATE TABLE IF NOT EXISTS assistant_parse_runs (
 id INTEGER PRIMARY KEY, expense_id INTEGER NOT NULL REFERENCES expenses(id) ON DELETE CASCADE,
 parser_version TEXT NOT NULL, result_json TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS assistant_item_quantities (
 item_id INTEGER PRIMARY KEY REFERENCES assistant_receipt_items(id) ON DELETE CASCADE,
 parser_version TEXT NOT NULL, parsed_json TEXT NOT NULL
);
