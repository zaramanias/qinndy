import json
import sqlite3
from pathlib import Path
from unittest.mock import patch
import pytest
import db
from assistant_foundation.writer import save, reprocess
from assistant_foundation.service import AssistantReader


@pytest.fixture
def migrated(tmp_path, monkeypatch):
    monkeypatch.setenv("QINNDY_ASSISTANT_ITEMS_ENABLED", "1")
    path=tmp_path/'db.sqlite'
    with patch.object(db,'DB_PATH',str(path)):
        db.init_db()
        with db.get_connection() as c:
            c.execute("INSERT INTO users(id,username,name,password_hash) VALUES(1,'a','A','x'),(2,'b','B','x')")
            c.commit()
            from assistant_foundation.migrations import migrate
            migrate(c)
        yield path


SOURCE={'lines':['SHOP','ARTICULOS','LECHE 2,00','PAN 1,00','TOTAL 3,00'], 'raw_ocr':'original evidence'}


def test_atomic_idempotent_reprocess(migrated):
    eid=db.add_expense(1,'2026-09-01','SHOP','groceries',3,'a.jpg',item_source=SOURCE)
    with db.get_connection() as c:
        raw=c.execute('SELECT source_json FROM assistant_receipt_sources').fetchone()[0]
        assert len(c.execute('SELECT * FROM assistant_receipt_items').fetchall())==2
        save(c,1,eid,SOURCE,3)
        assert c.execute('SELECT COUNT(*) FROM assistant_parse_runs').fetchone()[0]==1
        c.execute("INSERT INTO assistant_products VALUES(1,'milk')")
        c.execute("INSERT INTO assistant_product_aliases VALUES('leche',1,'es','reviewed')")
        reprocess(c,1,eid,version='v2')
        assert c.execute('SELECT source_json FROM assistant_receipt_sources').fetchone()[0]==raw
        assert c.execute("SELECT normalized_name FROM assistant_receipt_items WHERE original_name='LECHE'").fetchone()[0]=='milk'
        assert c.execute('SELECT COUNT(*) FROM assistant_parse_runs').fetchone()[0]==2
        with pytest.raises(ValueError): reprocess(c,2,eid)
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("UPDATE assistant_receipt_sources SET source_json='{}'")
    assert not AssistantReader(migrated,2).products('milk','2026-09-01','2026-10-01')['items']


def test_rollback(migrated):
    with patch('assistant_foundation.writer.extract_receipt_items',side_effect=RuntimeError('failure')):
        with pytest.raises(RuntimeError):
            db.add_expense(1,'2026-09-01','SHOP','groceries',3,'a.jpg',item_source=SOURCE)
    with db.get_connection() as c:
        assert c.execute('SELECT COUNT(*) FROM expenses').fetchone()[0]==0
        assert c.execute('SELECT COUNT(*) FROM assistant_receipt_sources').fetchone()[0]==0


def test_unknown_fields_and_legacy(migrated):
    db.add_expense(1,'2026-09-01','SHOP','groceries',3,'a.jpg',item_source=SOURCE)
    db.add_expense(1,'2026-09-01','SHOP','groceries',4,'old.jpg')
    with db.get_connection() as c:
        row=c.execute('SELECT * FROM assistant_receipt_items LIMIT 1').fetchone()
        for field in ('quantity','quantity_unit','package_size','package_unit','unit_price','currency','product_id'):
            assert row[field] is None
        assert c.execute('SELECT COUNT(*) FROM expenses').fetchone()[0]==2


def test_explicit_weight(migrated):
    source={'lines':['SHOP','ARTICULOS','POLLO 3,00','0,500 kg x 6,00','TOTAL 3,00']}
    db.add_expense(1,'2026-09-01','SHOP','groceries',3,'a.jpg',item_source=source)
    with db.get_connection() as c:
        row=c.execute('SELECT * FROM assistant_receipt_items').fetchone()
        assert row['quantity'] is None and row['quantity_unit'] is None  # no geometry or explicit rate units
        assert row['package_size'] is None  # purchased weight is not package volume


def test_pending_confirm_replay(migrated, tmp_path):
    from receipt_models import ReceiptResult, ReceiptContext
    from receipt_service import ReceiptAnalysis, PreparedReceipt
    from api_receipt_lifecycle import prepare_api_receipt, confirm_api_pending_receipt, get_api_pending_receipt
    image=tmp_path/'receipt.jpg'; image.write_bytes(b'fixture')
    receipt=ReceiptResult('SHOP','groceries',3,'2026-09-01')
    analysis=ReceiptAnalysis(receipt,None,(),ReceiptContext(),item_source=SOURCE)
    prepared=PreparedReceipt(str(image),image.name,'hash',analysis,receipt)
    with patch('receipt_service.prepare_receipt',return_value=prepared):
        pending=prepare_api_receipt(1,tmp_path,b'fixture','.jpg')
    assert get_api_pending_receipt(1,pending.pending_receipt_id).analysis.item_source==SOURCE
    with patch('receipt_service.update_receipt_merchant_memory'):
        first=confirm_api_pending_receipt(1,pending.pending_receipt_id,tmp_path,receipt)
        assert confirm_api_pending_receipt(1,pending.pending_receipt_id,tmp_path,receipt)==first
    with db.get_connection() as c:
        assert c.execute('SELECT COUNT(*) FROM expenses').fetchone()[0]==1
        assert c.execute('SELECT COUNT(*) FROM assistant_receipt_items').fetchone()[0]==2


def test_quantity_reprocessing_and_service(migrated):
    source={'lines':['SHOP','ARTICULOS','LECHE 6x1L 9,00','TOTAL 9,00']}
    eid=db.add_expense(1,'2026-09-01','SHOP','groceries',9,'pack.jpg',item_source=source)
    with db.get_connection() as c:
        raw=c.execute('SELECT source_json FROM assistant_receipt_sources').fetchone()[0]
        c.execute("UPDATE assistant_item_quantities SET parser_version='old'")
        reprocess(c,1,eid,version='storage-next')
        assert c.execute('SELECT source_json FROM assistant_receipt_sources').fetchone()[0]==raw
        assert c.execute('SELECT parser_version FROM assistant_item_quantities').fetchone()[0]=='quantities-v2'
        p=json.loads(c.execute('SELECT parsed_json FROM assistant_item_quantities').fetchone()[0])
        assert p['pack_count']=='6' and p['purchase_quantity'] is None
    r=AssistantReader(migrated,1).product_quantities('LECHE','2026-09-01','2026-10-01')
    assert r['occurrence_count']==1 and r['coverage']['volume']['missing_items']==1
    assert r['status']=='partial'
    assert AssistantReader(migrated,2).product_quantities('LECHE','2026-09-01','2026-10-01')['occurrence_count']==0

def test_optional_geometry_reaches_extractor_without_changing_raw(migrated):
    from receipt_items import extract_receipt_items
    geometry={'coordinates':'normalized-bottom-left','observations':[],'line_sources':[[]]*5,'warnings':[]}
    source={**SOURCE,'geometry':geometry}
    seen=[]
    def capture(lines,**kwargs):
        seen.append(getattr(lines,'geometry',None))
        return extract_receipt_items(lines,**kwargs)
    with patch('assistant_foundation.writer.extract_receipt_items',side_effect=capture):
        db.add_expense(1,'2026-09-01','SHOP','groceries',3,'geometry.jpg',item_source=source)
    assert seen==[geometry]
    with db.get_connection() as conn:
        assert json.loads(conn.execute('SELECT source_json FROM assistant_receipt_sources').fetchone()[0])==source


def test_unready_guard_precedes_insert_and_keeps_duplicate_precedence(migrated):
    from assistant_foundation import migrations
    with db.get_connection() as conn:
        conn.execute("UPDATE assistant_schema_migrations SET checksum='synthetic-invalid'")
    statements = []
    connect = db.get_connection
    def traced_connection():
        conn = connect()
        conn.set_trace_callback(statements.append)
        return conn
    with patch.object(db, 'get_connection', side_effect=traced_connection), \
         patch.object(migrations, 'migrate', side_effect=AssertionError('no automatic migration')):
        for _ in range(2):
            with pytest.raises(db.ReceiptItemsUnavailableError):
                db.add_expense(1, '2030-02-04', 'SYNTHETIC MARKET', 'groceries', 3,
                               'synthetic.jpg', item_source=SOURCE)
    assert not any(sql.lstrip().upper().startswith('INSERT INTO EXPENSES ') for sql in statements)
    with db.get_connection() as conn:
        for table in ('expenses', 'expense_feedback', 'assistant_receipt_sources',
                      'assistant_parse_runs', 'assistant_receipt_items'):
            assert conn.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0] == 0
    # Existing same-file/possible-duplicate outcomes still precede readiness.
    db.add_expense(1, '2030-02-04', 'SYNTHETIC MARKET', 'groceries', 3,
                   'existing.jpg', file_hash='synthetic-hash')
    with pytest.raises(db.ExactReceiptDuplicateError):
        db.add_expense(1, '2030-02-04', 'SYNTHETIC MARKET', 'groceries', 3,
                       'existing.jpg', file_hash='synthetic-hash',
                       item_source=SOURCE, confirm_duplicate=False)
    with pytest.raises(db.DuplicatePurchaseCandidateError):
        db.add_expense(1, '2030-02-04', 'SYNTHETIC MARKET', 'groceries', 3,
                       'different.jpg', item_source=SOURCE, confirm_duplicate=False)
    with pytest.raises(db.ReceiptItemsUnavailableError):
        db.add_expense(1, '2030-02-04', 'SYNTHETIC MARKET', 'groceries', 3,
                       'different.jpg', item_source=SOURCE, confirm_duplicate=True)
    with db.get_connection() as conn:
        assert conn.execute('SELECT COUNT(*) FROM expenses').fetchone()[0] == 1
