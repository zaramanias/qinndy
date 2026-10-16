"""Targeted evidence-layer contracts; synthetic DB only, no OCR/provider/startup."""
from dataclasses import asdict, FrozenInstanceError
import json
from pathlib import Path
import sqlite3
from unittest.mock import Mock

import pytest

from assistant_foundation import migrations, writer
from assistant_foundation.evidence_reader import EvidenceReader, EvidenceReadError


@pytest.fixture
def evidence_db(tmp_path, monkeypatch):
    path = tmp_path / 'evidence.sqlite'
    c = sqlite3.connect(path)
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('''CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL,
        date TEXT, company TEXT,category TEXT,amount REAL,filename TEXT)''')
    c.executemany('INSERT INTO expenses VALUES(?,?,?,?,?,?,?)', [
        (1, 10, '2026-10-03', 'Charter', 'groceries', 2.93, 'a.jpg'),
        (2, 20, '2026-10-03', 'Other private merchant', 'groceries', 999, 'b.jpg'),
        (3, 10, '2026-09-30', 'Old receipt', 'groceries', 5, 'old.jpg'),
        (4, 10, '2026-10-04', 'Manual', 'other', 7, 'manual expense'),
        (5, 10, '2026-10-01', 'Start', 'other', 1, 'start.jpg'),
    ])
    c.commit()
    migrations.migrate(c)
    lines = ['Charter', 'Cant Articulo Importe EUROS', '1 BANANA 1,94', '1 PEPINO HOLANDES 0,99',
             'TOTAL 2,93', 'NIE Socio-Cliente PRIVATE-CUSTOMER']
    source = {'source':'receipt-ocr-v1', 'lines':lines, 'raw_ocr':'\n'.join(lines),
              'geometry':{'schema':'vision-observations-v1','coordinates':'normalized-bottom-left',
                          'warnings':[], 'line_sources':[[i] for i in range(len(lines))],
                          'observations':[{'source_index':i,'raw_text':text,'text':text,
                                           'x':0.1,'y':0.8-i*0.1,'width':0.8,'height':0.05,
                                           'confidence':0.9} for i,text in enumerate(lines)]}}
    monkeypatch.setenv('QINNDY_PRODUCT_IDENTITY_ENABLED','1')
    writer.save(c, 10, 1, source, 2.93)
    # Other owner's receipt has independent source/items too.
    writer.save(c, 20, 2, source, 2.93)
    c.commit()
    c.close()
    storage = tmp_path / 'users'
    (storage/'10').mkdir(parents=True)
    (storage/'10'/'a.jpg').write_bytes(b'not-decoded-by-reader')
    return path, storage


@pytest.fixture
def reader(evidence_db):
    path, storage = evidence_db
    return EvidenceReader._from_authenticated_user(10, path, storage_root=storage)


def update_json(path, table, column, where, mutate):
    with sqlite3.connect(path) as c:
        row = c.execute(f'SELECT {column} FROM {table} WHERE {where}').fetchone()
        data = json.loads(row[0])
        mutate(data)
        c.execute(f'UPDATE {table} SET {column}=? WHERE {where}', (json.dumps(data),))


def test_expense_record_currency_and_receipt(reader):
    e = reader.get_expense(1)
    assert e.expense_id == 1 and e.amount.value == '2.93'
    assert e.amount.status == 'APPLICATION_RECORD'
    assert e.currency.value is None and e.currency.status == 'UNKNOWN'
    receipt = reader.get_receipt(1)
    assert receipt.receipt_id == receipt.expense.expense_id == 1
    assert receipt.image_status == 'AVAILABLE'
    assert receipt.raw_ocr_available and receipt.ordered_lines_available and receipt.geometry_available
    assert receipt.item_count == 2 and receipt.extraction_coverage == 'partial'
    assert receipt.parsed_receipt_total.status == 'PARSED'
    assert receipt.current_total_matches_parse is True


def test_unknown_item_independent_verified_money_and_provenance(reader):
    page = reader.list_items(1)
    banana, cucumber = page.rows
    assert banana.literal_name.value == 'BANANA'
    assert banana.concept.value is None and banana.concept.reason == 'unidentified'
    assert banana.literal_name.status == 'VERIFIED'
    assert banana.monetary.line_total.value == '1.94'
    assert banana.monetary.currency.value == 'EUR'
    assert banana.monetary.spend_eligible
    assert banana.monetary.parsed_gross_amount.value == '1.94'
    assert banana.monetary.parsed_discount_amount.value == '0'
    assert banana.monetary.parsed_net_amount.status == 'PARSED'
    assert banana.purchase_quantity.value == '1'
    assert banana.quantity_semantics.status == banana.physical_items.status == 'UNKNOWN'
    assert banana.monetary.unit_price.value == '1.94'
    assert banana.monetary.unit_price.status == 'PARSED'  # derived candidate != verified printed unit price
    assert banana.provenance.integrity == 'BOUND'
    assert banana.provenance.parse_run_id is not None
    assert banana.provenance.source_line_indexes == (2,)
    assert banana.source_lines[0].index == 2
    assert banana.source_lines[0].text == '1 BANANA 1,94'
    observation = banana.source_lines[0].observations[0]
    assert observation.source_index == 2 and observation.confidence == 0.9
    assert observation.coordinates == 'normalized-bottom-left'
    assert cucumber.concept.status == 'VERIFIED'
    assert cucumber.concept.value.endswith(':cucumber')
    assert [r.ordinal for r in page.rows] == [0,1]


def test_deterministic_immutable_minimized_output(reader):
    page = reader.list_items(1)
    assert page == reader.list_items(1)
    wire = json.dumps(page.to_dict())
    for forbidden in ('user_id','filename','authority_manifest_hash','source_hash','verification_hash',
                      'PRIVATE-CUSTOMER','raw_ocr','db_path','a.jpg'):
        assert forbidden not in wire
    with pytest.raises(FrozenInstanceError):
        page.rows[0].ordinal = 99


@pytest.mark.parametrize('method', ['get_expense','get_receipt','list_items'])
def test_cross_user_and_missing_identical(reader, method, monkeypatch):
    spy = Mock(side_effect=AssertionError('foreign source was touched'))
    monkeypatch.setattr(reader, '_receipt_data', spy)
    assert getattr(reader, method)(2) is None
    assert getattr(reader, method)(9999) is None
    spy.assert_not_called()


def test_date_scope_end_exclusive_and_pagination(reader):
    page = reader.list_expenses('2026-10-01', '2026-10-04', limit=1)
    assert [r.expense_id for r in page.rows] == [1]
    assert page.has_more and page.next_offset == 1
    next_page = reader.list_expenses('2026-10-01', '2026-10-04', limit=1, offset=page.next_offset)
    assert [r.expense_id for r in next_page.rows] == [5] and not next_page.has_more
    assert reader.list_expenses('2026-01-01','2026-01-02').rows == ()
    items = reader.list_items(1, limit=1)
    assert items.has_more and items.next_offset == 1
    assert reader.list_items(1, limit=1, offset=1).rows[0].ordinal == 1


@pytest.mark.parametrize('start,end', [('2026-10-01','2026-10-01'),('2026-10-03','2026-10-01'),
    ('2026-02-30','2026-03-01'),('20261001','2026-10-04'),('2024-01-01','2026-01-01'),(None,'2026-10-04')])
def test_invalid_dates(reader,start,end):
    with pytest.raises(EvidenceReadError,match='invalid_date_range'):
        reader.list_expenses(start,end)


@pytest.mark.parametrize('kwargs', [{'limit':0},{'limit':51},{'limit':True},{'offset':-1},{'offset':10001},{'offset':'1'}])
def test_bounds(reader, kwargs):
    with pytest.raises(EvidenceReadError,match='invalid_pagination'):
        reader.list_items(1, **kwargs)
    with pytest.raises(EvidenceReadError,match='invalid_pagination'):
        reader.list_expenses('2026-10-01','2026-10-04',**kwargs)


@pytest.mark.parametrize('value',[True,'1',0,-1,2**63])
def test_invalid_ids(reader,value):
    with pytest.raises(EvidenceReadError,match='invalid_id'):
        reader.get_receipt(value)


def test_missing_source_and_manual(reader):
    receipt = reader.get_receipt(3)
    assert receipt.provenance.integrity == 'MISSING'
    assert receipt.image_status == 'MISSING'
    assert not receipt.raw_ocr_available and receipt.extraction_coverage == 'unknown'
    items = reader.list_items(3)
    assert not items.rows and items.persistence == 'MISSING'
    assert reader.get_receipt(4) is None
    assert reader.get_expense(4).receipt_reference is False


def test_no_assistant_schema(tmp_path):
    path = tmp_path/'legacy.sqlite'
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE expenses(id INTEGER,user_id INTEGER,date TEXT,company TEXT,category TEXT,amount REAL,filename TEXT)')
        c.execute("INSERT INTO expenses VALUES(1,10,'2026-10-01','Legacy','groceries',1,'old.jpg')")
    reader = EvidenceReader._from_authenticated_user(10,path)
    assert reader.get_expense(1).currency.status == 'UNKNOWN'
    assert reader.get_receipt(1).item_count is None
    assert reader.list_items(1).persistence == 'MISSING'
    assert reader.get_receipt(1).image_status == 'NOT_CHECKED'


@pytest.mark.parametrize('mutation', ['parsed','item','source','run','missing_quantity','missing_run','coverage','quantity_version','item_amount'])
def test_stale_or_missing_binding_never_verified(evidence_db,reader,mutation):
    path,_ = evidence_db
    if mutation == 'parsed':
        update_json(path,'assistant_item_quantities','parsed_json','item_id=1',
                    lambda d:d['verification']['line_total'].update(value='123.45'))
    elif mutation == 'item':
        with sqlite3.connect(path) as c:c.execute("UPDATE assistant_receipt_items SET raw_text='forged' WHERE id=1")
    elif mutation == 'source':
        with sqlite3.connect(path) as c:
            c.execute('DROP TRIGGER assistant_source_immutable')
            c.execute("UPDATE assistant_receipt_sources SET source_json='{}' WHERE expense_id=1")
    elif mutation == 'run':
        update_json(path,'assistant_parse_runs','result_json','expense_id=1',lambda d:d.update(quantities=[]))
    elif mutation == 'coverage':
        with sqlite3.connect(path) as c:c.execute("UPDATE assistant_receipt_coverage SET source_hash='wrong' WHERE expense_id=1")
    elif mutation == 'quantity_version':
        with sqlite3.connect(path) as c:c.execute("UPDATE assistant_item_quantities SET parser_version='future' WHERE item_id=1")
    elif mutation == 'item_amount':
        with sqlite3.connect(path) as c:c.execute("UPDATE assistant_receipt_items SET net_amount='99' WHERE id=1")
    else:
        with sqlite3.connect(path) as c:
            c.execute('DELETE FROM '+('assistant_item_quantities WHERE item_id=1' if mutation=='missing_quantity' else 'assistant_parse_runs WHERE expense_id=1'))
    item = reader.list_items(1).rows[0]
    assert item.provenance.integrity != 'BOUND'
    assert item.monetary.line_total.status != 'VERIFIED'
    assert not item.monetary.spend_eligible


def test_coherent_unconfirmed_field_keeps_original_status(evidence_db,reader):
    path,_ = evidence_db
    def change(p):p['verification']['line_total'].update(status='ambiguous',value='1.94')
    update_json(path,'assistant_item_quantities','parsed_json','item_id=1',change)
    update_json(path,'assistant_parse_runs','result_json','expense_id=1',lambda d:change(d['quantities'][0]['parsed']))
    item = reader.list_items(1).rows[0]
    assert item.provenance.integrity == 'BOUND'
    assert item.monetary.line_total.status == 'PARSED'
    assert item.monetary.line_total.stored_status == 'ambiguous'
    assert not item.monetary.spend_eligible


def test_bad_identity_does_not_hide_independent_money(evidence_db,reader):
    path,_=evidence_db
    with sqlite3.connect(path) as c:
        c.execute('DROP TRIGGER identity_no_update')
        c.execute("UPDATE occurrence_concept_identity SET decision_id='forged' WHERE item_id=2")
    item=reader.list_items(1).rows[1]
    assert item.concept.status == 'UNKNOWN' and item.concept.value is None
    assert item.monetary.spend_eligible


def test_expense_edit_does_not_rewrite_parse_currency_or_total(evidence_db,reader):
    path,_=evidence_db
    with sqlite3.connect(path) as c:c.execute('UPDATE expenses SET amount=10 WHERE id=1')
    receipt = reader.get_receipt(1)
    assert receipt.current_total_matches_parse is False
    assert receipt.expense.amount.value == '10.0'
    assert receipt.parsed_receipt_total.value == '2.93'
    assert receipt.expense.currency.status == 'UNKNOWN'


def test_read_only_and_no_schema_changes(evidence_db,reader):
    path,_=evidence_db
    before=path.read_bytes()
    reader.get_expense(1);reader.get_receipt(1);reader.list_items(1)
    reader.list_expenses('2026-10-01','2026-10-04')
    assert path.read_bytes()==before
    with pytest.raises(EvidenceReadError,match='evidence_unavailable'):
        with reader._snapshot() as c:c.execute('DELETE FROM expenses')
    assert path.read_bytes()==before


def test_auth_adapter_is_backend_bound(evidence_db,monkeypatch):
    from fastapi import FastAPI, Depends
    from fastapi.testclient import TestClient
    import api_auth,db
    from api_evidence_context import get_evidence_reader
    monkeypatch.setattr(db,'DB_PATH',str(evidence_db[0]))
    monkeypatch.setattr(api_auth,'resolve_api_token',lambda token:{'A':10,'B':20}.get(token))
    app=FastAPI()
    @app.get('/evidence/{eid}')
    def route(eid:int,reader=Depends(get_evidence_reader)):
        result=reader.get_expense(eid)
        return asdict(result) if result else None
    with TestClient(app) as client:
        assert client.get('/evidence/1').status_code==401
        assert client.get('/evidence/1',headers={'Authorization':'Bearer A'}).json()['expense_id']==1
        assert client.get('/evidence/1',headers={'Authorization':'Bearer B'}).json() is None
        assert client.get('/evidence/2',headers={'Authorization':'Bearer B'}).json()['expense_id']==2


def test_no_scope_or_SQL_arguments(reader):
    with pytest.raises(TypeError):reader.get_expense(1,user_id=20)
    with pytest.raises(TypeError):reader.list_items(1,sql='SELECT * FROM expenses')
    with pytest.raises(EvidenceReadError,match='unauthorized_scope'):
        EvidenceReader(object(),reader._db_path).get_expense(1)


def test_unbound_selector_cannot_read_customer_footer(evidence_db,reader):
    path,_=evidence_db
    with sqlite3.connect(path) as c:
        c.execute("UPDATE assistant_receipt_items SET source_lines_json='[5]' WHERE id=1")
    item=reader.list_items(1).rows[0]
    assert item.source_lines == ()
    assert item.provenance.integrity == 'UNBOUND'
    assert 'PRIVATE-CUSTOMER' not in json.dumps(asdict(item))


@pytest.mark.parametrize('status',['extracted','unknown','ambiguous','user-corrected'])
def test_stored_status_not_promoted_to_verified(evidence_db,reader,status):
    path,_=evidence_db
    def change(p):p['verification']['line_total']['status']=status
    update_json(path,'assistant_item_quantities','parsed_json','item_id=1',change)
    update_json(path,'assistant_parse_runs','result_json','expense_id=1',lambda d:change(d['quantities'][0]['parsed']))
    item=reader.list_items(1).rows[0]
    assert item.monetary.line_total.status == 'PARSED'
    assert item.monetary.line_total.stored_status == status
    assert not item.monetary.spend_eligible


def test_currency_missing_not_defaulted_from_merchant(evidence_db,reader):
    path,_=evidence_db
    def change(p):p['verification']['currency'].update(value=None,status='unknown');p['currency']=None
    update_json(path,'assistant_item_quantities','parsed_json','item_id=1',change)
    update_json(path,'assistant_parse_runs','result_json','expense_id=1',lambda d:change(d['quantities'][0]['parsed']))
    item=reader.list_items(1).rows[0]
    assert item.monetary.line_total.status == 'VERIFIED'
    assert item.monetary.currency.status == 'UNKNOWN'
    assert not item.monetary.spend_eligible


@pytest.mark.parametrize('payload',['{bad','[]','{"verification": {}, "verification": {}}','{"a":NaN}'])
def test_invalid_quantity_JSON_fails_closed(evidence_db,reader,payload):
    path,_=evidence_db
    with sqlite3.connect(path) as c:c.execute('UPDATE assistant_item_quantities SET parsed_json=? WHERE item_id=1',(payload,))
    item=reader.list_items(1).rows[0]
    assert not item.monetary.spend_eligible
    assert item.monetary.line_total.status == 'PARSED'


def test_missing_quantity_table_retains_raw_evidence(evidence_db,reader):
    path,_=evidence_db
    with sqlite3.connect(path) as c:c.execute('DROP TABLE assistant_item_quantities')
    item=reader.list_items(1).rows[0]
    assert item.raw_text.status == 'RAW_OCR'
    assert item.source_lines[0].text == '1 BANANA 1,94'
    assert item.monetary.line_total.status == 'PARSED'
    assert not item.monetary.spend_eligible


def test_output_and_text_bounds_are_explicit_errors(reader,monkeypatch):
    import assistant_foundation.evidence_reader as module
    monkeypatch.setattr(module,'MAX_OUTPUT_BYTES',32)
    with pytest.raises(EvidenceReadError,match='output_limit_exceeded'):reader.list_items(1)


def test_oversized_item_not_silently_truncated(evidence_db,reader):
    path,_=evidence_db
    with sqlite3.connect(path) as c:c.execute('UPDATE assistant_receipt_items SET raw_text=? WHERE id=1',('X'*513,))
    with pytest.raises(EvidenceReadError,match='evidence_too_large_or_invalid'):reader.list_items(1)


def test_image_reference_containment(evidence_db,reader):
    path,storage=evidence_db
    (storage/'secret.jpg').write_bytes(b'private')
    with sqlite3.connect(path) as c:c.execute("UPDATE expenses SET filename='../secret.jpg' WHERE id=1")
    assert reader.get_receipt(1).image_status == 'MISSING'


def test_unsupported_verification_version_not_trusted(evidence_db,reader):
    path,_=evidence_db
    def change(p):p['verification_version']='future-unreviewed'
    update_json(path,'assistant_item_quantities','parsed_json','item_id=1',change)
    update_json(path,'assistant_parse_runs','result_json','expense_id=1',lambda d:change(d['quantities'][0]['parsed']))
    assert not reader.list_items(1).rows[0].monetary.spend_eligible


def test_negative_extracted_discount_is_preserved_not_verified(evidence_db,reader):
    path,_=evidence_db
    with sqlite3.connect(path) as c:c.execute("UPDATE assistant_receipt_items SET discount_amount='-0.25' WHERE id=1")
    money=reader.list_items(1).rows[0].monetary
    assert money.parsed_discount_amount.value == '-0.25'
    assert money.parsed_discount_amount.status == 'PARSED'
