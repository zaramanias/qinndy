"""Internal transaction participant; never opens/commits a connection or runs OCR."""
import os
import logging
import hashlib
import json
from dataclasses import asdict
from receipt_items import extract_receipt_items
from item_classifier import classify_item
from assistant_foundation.service import alias_key

LOG = logging.getLogger(__name__)
VERSION = 'receipt-items-storage-v8-native-unit-table'


def enabled(conn):
    from assistant_foundation.migrations import ready
    return os.environ.get('QINNDY_ASSISTANT_ITEMS_ENABLED') == '1' and ready(conn)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, allow_nan=False)


def save(conn, user_id, expense_id, source, total, *, version=VERSION, reprocess=False):
    # Preserve caller transaction; rollback this complete receipt participant on any failure.
    if not conn.in_transaction:
        conn.execute('BEGIN')
    conn.execute('SAVEPOINT assistant_receipt_write')
    try:
        result = _save(conn, user_id, expense_id, source, total, version=version, reprocess=reprocess)
        conn.execute('RELEASE assistant_receipt_write')
        return result
    except BaseException:
        conn.execute('ROLLBACK TO assistant_receipt_write')
        conn.execute('RELEASE assistant_receipt_write')
        raise


def _save(conn, user_id, expense_id, source, total, *, version=VERSION, reprocess=False):
    if not conn.execute('SELECT 1 FROM expenses WHERE id=? AND user_id=?', (expense_id,user_id)).fetchone():
        raise ValueError('Expense unavailable')
    payload = encode(source)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    existing = conn.execute('SELECT source_hash FROM assistant_receipt_sources WHERE expense_id=?', (expense_id,)).fetchone()
    if existing:
        if existing[0] != digest:
            raise ValueError('RAW cannot be replaced')
        if not reprocess:
            return
    else:
        conn.execute('INSERT INTO assistant_receipt_sources(expense_id,source_json,source_hash) VALUES(?,?,?)',
                     (expense_id,payload,digest))
    from ocr_layout import ReceiptLines
    lines = ReceiptLines(source['lines'], geometry=source.get('geometry'), raw_ocr=source.get('raw_ocr',''))
    result = extract_receipt_items(lines, total=total)
    run = conn.execute('INSERT INTO assistant_parse_runs(expense_id,parser_version,result_json) VALUES(?,?,?)',
                 (expense_id,version,encode(asdict(result))))
    quantities_enabled = conn.execute("SELECT 1 FROM sqlite_master WHERE name='assistant_item_quantities'").fetchone() is not None
    if quantities_enabled:
        conn.execute('DELETE FROM assistant_item_quantities WHERE item_id IN (SELECT id FROM assistant_receipt_items WHERE expense_id=?)',(expense_id,))
    conn.execute('DELETE FROM assistant_receipt_items WHERE expense_id=?',(expense_id,))
    quantity_history = []
    ephemeral_items = []
    for ordinal, item in enumerate(result.items):
        if item.kind != 'product':
            continue  # All adjustments are retained in the versioned parse run, never double counted.
        classification = classify_item(item.name or '')
        alias = conn.execute('''SELECT p.id,p.canonical_name,a.provenance FROM assistant_product_aliases a
            JOIN assistant_products p ON p.id=a.product_id WHERE a.alias_key=?''', (alias_key(item.name or ''),)).fetchone()
        values = dict(expense_id=expense_id, ordinal=ordinal, raw_text=item.raw_text,
            original_name=item.name, normalized_name=alias[1] if alias else None,
            product_id=alias[0] if alias else None,
            quantity=str(item.quantity) if item.quantity is not None else None, quantity_unit=item.quantity_unit,
            gross_amount=str(item.gross_amount) if item.gross_amount is not None else None,
            discount_amount=str(item.discount_amount) if item.discount_amount is not None else None,
            net_amount=str(item.net_amount) if item.net_amount is not None else None,
            product_type=classification.product_type, category_id=classification.category_id,
            confidence=item.confidence, normalization_source=alias[2] if alias else None,
            source_lines_json=encode(item.source_lines), ambiguities_json=encode(item.ambiguities+item.finance_reasons),
            reliable=0, extractor_version=version)
        # Experimental output is not human-verified. Do not silently enable Assistant aggregates.
        cursor = conn.execute(f"INSERT INTO assistant_receipt_items({','.join(values)}) VALUES({','.join('?' for _ in values)})",tuple(values.values()))
        if quantities_enabled:
            from assistant_foundation.quantities import VERSION as quantity_version
            from assistant_foundation.verification import verify
            parsed = verify(item, result, lines, normalized_product=alias[0] if alias else None)
            # Persist original verification only; concept overlay is never SQL identity.
            quantity_history.append({'ordinal':ordinal,'parsed':parsed})
            conn.execute('INSERT INTO assistant_item_quantities VALUES(?,?,?)',
                         (cursor.lastrowid,quantity_version,encode(parsed)))
            from assistant_foundation.identity_integration import after_verification
            ephemeral = after_verification(item, parsed, source, digest,
                f'expense:{expense_id}:item:{ordinal}', existing_identity=alias[0] if alias else None)
            # A separate deployment opt-in: installing schema does not enable identity.
            if os.environ.get('QINNDY_PRODUCT_IDENTITY_ENABLED') == '1':
                from assistant_foundation.migrations import ready
                if ready(conn) and 'product_identity_overlay' in ephemeral:
                    from assistant_foundation.identity_integration import occurrence, authority
                    from assistant_foundation.identity_persistence import persist
                    evidence = occurrence(item, parsed, source, digest,
                        f'expense:{expense_id}:item:{ordinal}', existing_identity=alias[0] if alias else None)
                    # Re-resolve backend evidence; never trust a caller-provided identity dictionary.
                    try:
                        persist(conn, user_id, cursor.lastrowid, evidence, authority())
                    except Exception:
                        LOG.error('product_identity persistence_failed receipt_transaction_rollback')
                        raise
            ephemeral_items.append({'ordinal':ordinal,'parsed':ephemeral})
    conn.execute('UPDATE assistant_parse_runs SET result_json=? WHERE id=?',
                 (encode({**asdict(result), 'quantities':quantity_history}), run.lastrowid))
    conn.execute('INSERT OR REPLACE INTO assistant_receipt_coverage VALUES(?,?,?,?)',
                 (expense_id,'partial',digest,version))
    return {'items':ephemeral_items}


def reprocess(conn, user_id, expense_id, *, version=VERSION):
    row = conn.execute('''SELECT s.source_json,e.amount FROM assistant_receipt_sources s
        JOIN expenses e ON e.id=s.expense_id WHERE e.id=? AND e.user_id=?''',(expense_id,user_id)).fetchone()
    if row is None:
        raise ValueError('Source unavailable')
    save(conn,user_id,expense_id,json.loads(row[0]),row[1],version=version,reprocess=True)
