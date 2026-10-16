"""Independent system, personal and global merchant rules."""
from categories import normalize_category, migrate_category_columns
import re
import sqlite3
from pathlib import Path
from contextlib import closing

from runtime_paths import data_dir

DB_PATH = data_dir() / 'merchant_memory.db'
SYSTEM_RULES = {'nike': {'merchant': 'NIKE', 'category': 'clothing'}}


def normalize_name(value):
    """Conservative name normalization used only by correction memory."""
    text = re.sub(r"\s+", " ", (value or "").strip().casefold())
    # Accept dotted/spaced spellings, but only as a final legal form.
    text = re.sub(r"(?:^|[ ,]+)s\s*\.?\s*(?:l\s*\.?\s*u?|a)\s*\.?$", "", text)
    return re.sub(r"\s+", " ", text.replace(".", "")).strip()


def _brand_variant(current, previous, brand):
    if not brand:
        return False
    if current == brand:
        return True
    if not current.startswith(brand + " "):
        return False
    continuation = current[len(brand) + 1:]
    # Reuse only a continuation already present in the corrected legal name.
    # No substring/fuzzy matching of unrelated shops or shopping centres.
    previous_parts = previous.split()
    return any(continuation == " ".join(previous_parts[index:])
               for index in range(1, len(previous_parts)))



def init_memory(path=DB_PATH):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS merchant_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scope TEXT NOT NULL CHECK(scope IN ('personal', 'global')),
                user_id INTEGER,
                match_name TEXT NOT NULL,
                normalized_name TEXT NOT NULL,
                canonical_name TEXT NOT NULL,
                category TEXT NOT NULL,
                source TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK((scope='personal' AND user_id IS NOT NULL) OR
                      (scope='global' AND user_id IS NULL))
            );
            CREATE UNIQUE INDEX IF NOT EXISTS personal_rule_key
                ON merchant_rules(user_id, normalized_name) WHERE scope='personal';
            CREATE UNIQUE INDEX IF NOT EXISTS global_rule_key
                ON merchant_rules(normalized_name) WHERE scope='global';
            CREATE TABLE IF NOT EXISTS memory_migrations (name TEXT PRIMARY KEY);
        """)
        migrate_category_columns(conn, "merchant_rules", ("category",))


def _upsert(conn, user_id, match_name, canonical_name, category, source):
    key = normalize_name(match_name)
    if not key or not canonical_name or not category:
        return
    conn.execute("""
        INSERT INTO merchant_rules(scope,user_id,match_name,normalized_name,canonical_name,category,source)
        VALUES ('personal',?,?,?,?,?,?)
        ON CONFLICT(user_id,normalized_name) WHERE scope='personal'
        DO UPDATE SET match_name=excluded.match_name, canonical_name=excluded.canonical_name,
                      category=excluded.category, source=excluded.source,
                      updated_at=strftime('%Y-%m-%d %H:%M:%f','now')
    """, (user_id, match_name, key, canonical_name, normalize_category(category), source))


def save_correction(user_id, prediction, final, path=DB_PATH):
    if (prediction.merchant, normalize_category(prediction.category)) == (final.merchant, normalize_category(final.category)):
        return
    init_memory(path)
    with closing(sqlite3.connect(path)) as conn, conn:
        _upsert(conn, user_id, prediction.merchant, final.merchant, final.category, 'confirmation')


def backfill(expenses_path, path=DB_PATH):
    init_memory(path)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        if conn.execute("SELECT 1 FROM memory_migrations WHERE name='expense_feedback_v1'").fetchone():
            return
        with closing(sqlite3.connect(Path(expenses_path).resolve().as_uri() + '?mode=ro', uri=True)) as source:
            if not source.execute("SELECT 1 FROM sqlite_master WHERE name='expense_feedback'").fetchone():
                return
            rows = source.execute("""
                SELECT user_id,predicted_merchant,final_merchant,final_category
                FROM expense_feedback
                WHERE predicted_merchant IS NOT final_merchant OR predicted_category IS NOT final_category
                ORDER BY created_at, id
            """)
            for uid, predicted, final, category in rows:
                _upsert(conn, uid, predicted, final, category, 'expense_feedback_backfill')
        conn.execute("INSERT INTO memory_migrations(name) VALUES ('expense_feedback_v1')")


def lookup_rule(user_id, merchant, path=DB_PATH):
    key = normalize_name(merchant)
    if not key:
        return None
    if Path(path).exists():
        with closing(sqlite3.connect(path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT * FROM merchant_rules
                WHERE (scope='personal' AND user_id=?) OR scope='global'
                ORDER BY CASE scope WHEN 'personal' THEN 0 ELSE 1 END,
                         priority DESC, updated_at DESC, id DESC
            """, (user_id,))
            for row in rows:
                if key == row['normalized_name'] or _brand_variant(key, row['normalized_name'], normalize_name(row['canonical_name'])):
                    return {'merchant': row['canonical_name'], 'category': normalize_category(row['category'])}
    rule = SYSTEM_RULES.get(key)
    return dict(rule) if rule else None
