"""Explicit opt-in migration. Never called by application startup.

Only an empty assistant namespace or an exact ledger-backed installation is accepted.
DDL executes statement-by-statement inside BEGIN IMMEDIATE (no executescript commit).
"""
import hashlib
import json
import sqlite3
from pathlib import Path

VERSION = "assistant-persistence-1"
ROOT = Path(__file__).parent
LEDGER = """CREATE TABLE assistant_schema_migrations (
 migration_id TEXT PRIMARY KEY, checksum TEXT NOT NULL, schema_fingerprint TEXT NOT NULL,
 installed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)"""

def statements(script):
    buffer = ""
    for line in script.splitlines(True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            yield buffer.strip()
            buffer = ""
    if buffer.strip():
        raise ValueError("incomplete_migration_statement")

def bundle():
    base = (ROOT / 'schema.sql').read_text().replace(' IF NOT EXISTS', '')
    return list(statements(base)) + list(statements((ROOT / 'identity_schema.sql').read_text())) + [LEDGER]

def checksum():
    return hashlib.sha256(json.dumps(bundle(), separators=(',', ':')).encode()).hexdigest()

def inventory(conn):
    return [tuple(r) for r in conn.execute("""SELECT type,name,tbl_name,sql FROM sqlite_master
        WHERE (name LIKE 'assistant_%' OR name LIKE 'occurrence_concept_%' OR name='identity_no_update'
        OR tbl_name LIKE 'assistant_%' OR tbl_name='occurrence_concept_identity')
        AND sql IS NOT NULL ORDER BY type,name""")]

def fingerprint(conn):
    return hashlib.sha256(json.dumps(inventory(conn), separators=(',', ':')).encode()).hexdigest()

def expected_fingerprint():
    with sqlite3.connect(':memory:') as c:
        c.execute('CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT)')
        for sql in bundle():
            c.execute(sql)
        return fingerprint(c)

def ready(conn):
    try:
        if conn.execute('PRAGMA foreign_keys').fetchone()[0] != 1:
            return False
        rows = conn.execute('SELECT migration_id,checksum,schema_fingerprint FROM assistant_schema_migrations').fetchall()
        return [tuple(r) for r in rows] == [(VERSION, checksum(), expected_fingerprint())] and fingerprint(conn) == expected_fingerprint()
    except sqlite3.DatabaseError:
        return False

def migrate(conn):
    if conn.in_transaction:
        raise ValueError('migration_requires_idle_connection')
    if conn.execute('PRAGMA foreign_keys').fetchone()[0] != 1:
        raise ValueError('foreign_keys_required')
    conn.execute('BEGIN IMMEDIATE')
    try:
        columns = {r[1] for r in conn.execute('PRAGMA table_info(expenses)')}
        if not {'id','user_id','date'} <= columns:
            raise ValueError('expenses_prerequisite_missing')
        before = inventory(conn)
        if before:
            if not ready(conn):
                raise ValueError('incompatible_or_partial_schema')
            applied = False
        else:
            for sql in bundle():
                conn.execute(sql)
            fp = fingerprint(conn)
            if fp != expected_fingerprint():
                raise ValueError('post_schema_fingerprint')
            conn.execute('INSERT INTO assistant_schema_migrations(migration_id,checksum,schema_fingerprint) VALUES(?,?,?)',
                         (VERSION, checksum(), fp))
            applied = True
        if conn.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('foreign_key_check_failed')
        if [r[0] for r in conn.execute('PRAGMA integrity_check')] != ['ok']:
            raise ValueError('integrity_check_failed')
        conn.commit()
        return {'applied': applied, 'version': VERSION, 'checksum': checksum(), 'schema_fingerprint': fingerprint(conn)}
    except BaseException:
        conn.rollback()
        raise
