"""Account snapshots at creation only; synthetic rows, no receipt currency inference."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import json
import threading
from unittest.mock import patch

import pandas as pd
from pydantic import ValidationError
import pytest

import db
from account_currency import ExpenseCurrencySource
from api_models import ExpenseResponse
from tests.test_account_currency import account_db, client, headers


BODY = {'merchant': 'Synthetic Shop', 'category': 'groceries', 'total': 3, 'date': '2030-02-04'}


def snapshot(eid):
    row = db.get_user_expense(1, eid)
    return row['currency'], row['currency_source']


@pytest.mark.parametrize('uid,currency', [(1, 'EUR'), (2, 'GBP'), (1, None)])
def test_manual_api_creation_and_reads_are_owner_scoped(client, uid, currency):
    if currency:
        db.set_account_currency(uid, currency)
    # A foreign account's currency must never become an implicit fallback.
    db.set_account_currency(3 - uid, 'CHF')
    auth = headers(uid)
    r = client.post('/expenses?user_id=' + str(3 - uid), headers=auth, json=BODY)
    if currency is None:
        assert r.status_code == 403
        # HTTP gate does not change internal NULL-snapshot policy.
        eid = db.add_expense(uid, BODY['date'], BODY['merchant'], 'groceries', 3, 'manual internal')
        row = db.get_user_expense(uid, eid)
        assert (row['currency'], row['currency_source']) == (None, None)
        return
    assert r.status_code == 201
    result = r.json()
    assert result['currency'] == currency
    assert result['currency_source'] == ('ACCOUNT_PRIMARY' if currency else None)
    assert result['merchant'] == BODY['merchant'] and result['total'] == 3
    row = db.get_user_expense(uid, result['id'])
    assert row['user_id'] == uid and row['currency'] == currency
    assert db.get_user_expense(3 - uid, result['id']) is None
    listing = client.get('/expenses?user_id=' + str(3 - uid), headers=auth)
    assert listing.status_code == 200 and listing.json() == [result]
    assert client.get('/expenses', headers=headers(3 - uid)).json() == []
    patch_result = client.patch('/expenses/' + str(result['id']), headers=auth, json={'total': 4})
    assert patch_result.status_code == 200
    assert patch_result.json()['currency'] == currency
    assert patch_result.json()['currency_source'] == result['currency_source']


def test_latest_primary_before_creation_and_existing_409(client):
    auth = headers()
    assert client.put('/account/currency', headers=auth, json={'currency': 'EUR'}).status_code == 200
    assert client.put('/account/currency', headers=auth, json={'currency': 'GBP'}).status_code == 200
    r = client.post('/expenses', headers=auth, json=BODY)
    assert r.status_code == 201
    assert (r.json()['currency'], r.json()['currency_source']) == ('GBP', 'ACCOUNT_PRIMARY')
    assert client.put('/account/currency', headers=auth, json={'currency': 'EUR'}).status_code == 409
    assert client.put('/account/currency', headers=auth, json={'currency': 'GBP'}).status_code == 200
    assert snapshot(r.json()['id']) == ('GBP', 'ACCOUNT_PRIMARY')


def test_legacy_and_new_snapshots_survive_init_and_edits(client):
    legacy = db.add_expense(1, BODY['date'], 'Legacy Synthetic', 'groceries', 2, 'manual legacy')
    db.set_account_currency(1, 'EUR')  # First selection allowed with legacy rows.
    fresh = db.add_expense(1, BODY['date'], BODY['merchant'], 'groceries', 3, 'manual fresh')
    db.init_db()
    assert snapshot(legacy) == (None, None)
    assert snapshot(fresh) == ('EUR', 'ACCOUNT_PRIMARY')
    # Simulate a future/admin account update in the disposable DB: edits still
    # must not re-derive either legacy or existing snapshot currency.
    with closing(db.get_connection()) as conn, conn:
        conn.execute("UPDATE users SET primary_currency='GBP' WHERE id=1")
    for eid, expected in [(legacy, (None, None)), (fresh, ('EUR', 'ACCOUNT_PRIMARY'))]:
        r = client.patch('/expenses/' + str(eid), headers=headers(), json={
            'merchant': 'Edited Synthetic', 'total': 4, 'date': '2030-02-05', 'category': 'home'})
        assert r.status_code == 200
        assert (r.json()['currency'], r.json()['currency_source']) == expected
        assert snapshot(eid) == expected
    listing = {r['id']: r for r in client.get('/expenses', headers=headers()).json()}
    assert listing[legacy]['currency'] is None and listing[legacy]['currency_source'] is None
    assert listing[fresh]['currency'] == 'EUR'


def test_currency_is_not_a_client_editable_field(client):
    eid = db.add_expense(1, BODY['date'], BODY['merchant'], 'groceries', 3, 'manual')
    for field in ('currency', 'currency_source'):
        r = client.patch('/expenses/' + str(eid), headers=headers(), json={field: 'ACCOUNT_PRIMARY'})
        assert r.status_code == 422
        assert client.post('/expenses', headers=headers(), json={**BODY, field: 'GBP'}).status_code == 422
    assert snapshot(eid) == (None, None)


def test_receipt_confirmation_uses_account_not_item_ocr_currency(account_db, tmp_path, monkeypatch):
    from assistant_foundation import migrations
    from api_receipt_lifecycle import prepare_api_receipt, confirm_api_pending_receipt
    from receipt_models import ReceiptContext, ReceiptResult
    from receipt_service import ReceiptAnalysis, PreparedReceipt
    monkeypatch.setenv('QINNDY_ASSISTANT_ITEMS_ENABLED', '1')
    db.set_account_currency(1, 'GBP')
    with closing(db.get_connection()) as conn:
        migrations.migrate(conn)  # Disposable fixture only.
    receipt = ReceiptResult(BODY['merchant'], 'groceries', 3, BODY['date'])
    lines = ['SYNTHETIC MARKET', 'Cant Articulo Importe EUROS',
             '2 ARROZ SINTETICO 3,00', 'TOTAL 3,00 EUR']
    source = {'source': 'receipt-ocr-v1', 'lines': lines, 'raw_ocr': '\n'.join(lines)}
    analysis = ReceiptAnalysis(receipt, None, (), ReceiptContext(), item_source=source)
    image = tmp_path / 'synthetic-receipt.jpg'
    image.write_bytes(b'synthetic-image')
    prepared = PreparedReceipt(str(image), image.name, 'synthetic-hash', analysis, replace(receipt))
    with patch('receipt_service.prepare_receipt', return_value=prepared), \
         patch('receipt_service.recognize_receipt', side_effect=AssertionError('no OCR/network')):
        pending = prepare_api_receipt(1, tmp_path, b'synthetic-image', '.jpg')
        first = confirm_api_pending_receipt(1, pending.pending_receipt_id, tmp_path, receipt)
        assert first['status'] == 'ok'
        assert confirm_api_pending_receipt(1, pending.pending_receipt_id, tmp_path, receipt) == first
    with closing(db.get_connection()) as conn:
        row = conn.execute('SELECT id,currency,currency_source FROM expenses').fetchone()
        assert (row['currency'], row['currency_source']) == ('GBP', 'ACCOUNT_PRIMARY')
        assert conn.execute('SELECT COUNT(*) FROM expenses').fetchone()[0] == 1
        for table in ('assistant_receipt_sources', 'assistant_parse_runs', 'assistant_receipt_items'):
            assert conn.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0] == 1
        item = json.loads(conn.execute('SELECT parsed_json FROM assistant_item_quantities').fetchone()[0])
        assert item['verification']['currency']['value'] == 'EUR'
        # Item evidence remains independent: never promote it to receipt authority.
        assert item['verification']['currency']['status'] == 'verified'


@pytest.mark.parametrize('currency', ['EUR', None])
def test_bulk_editor_additions_use_same_policy_without_exposing_editable_metadata(account_db, currency):
    if currency:
        db.set_account_currency(1, currency)
    original = db.get_user_expenses(1)
    new = pd.DataFrame([{'id': None, 'Дата': BODY['date'], 'Организация': BODY['merchant'],
                         'Категория': 'groceries', 'Сумма (€)': 3, 'Файл': 'manual bulk',
                         'currency': 'USD', 'currency_source': 'forged'}])
    db.sync_user_expenses(1, new, original)
    frame = db.get_user_expenses(1)
    assert 'currency' not in frame.columns and 'currency_source' not in frame.columns
    eid = int(frame.iloc[0]['id'])
    assert snapshot(eid) == (currency, 'ACCOUNT_PRIMARY' if currency else None)
    edited = frame.copy()
    edited.loc[0, 'Сумма (€)'] = 4
    db.sync_user_expenses(1, edited, frame)
    assert snapshot(eid) == (currency, 'ACCOUNT_PRIMARY' if currency else None)


def test_snapshot_lookup_and_insert_serialize_with_primary_change(account_db):
    db.set_account_currency(1, 'EUR')
    connect = db.get_connection
    began = threading.Event()
    statements = []
    def traced_connection():
        conn = connect()
        def trace(sql):
            statements.append(sql)
            if sql == 'BEGIN IMMEDIATE':
                began.set()
        conn.set_trace_callback(trace)
        return conn
    with ThreadPoolExecutor(max_workers=1) as executor:
        with closing(connect()) as setter, setter:
            setter.execute('BEGIN IMMEDIATE')
            setter.execute("UPDATE users SET primary_currency='GBP' WHERE id=1")
            with patch.object(db, 'get_connection', side_effect=traced_connection):
                future = executor.submit(db.add_expense, 1, BODY['date'], BODY['merchant'], 'groceries', 3, 'manual race')
                assert began.wait(3)
                setter.commit()
                eid = future.result(timeout=5)
    assert snapshot(eid) == ('GBP', 'ACCOUNT_PRIMARY')
    lookup = next(i for i, sql in enumerate(statements) if sql.startswith('SELECT primary_currency FROM users'))
    insert = next(i for i, sql in enumerate(statements) if sql.startswith('INSERT INTO expenses'))
    assert statements.index('BEGIN IMMEDIATE') < lookup < insert
    with pytest.raises(db.AccountCurrencyConflictError):
        db.set_account_currency(1, 'EUR')


def test_expense_source_vocabulary_rejects_arbitrary_values():
    assert [source.value for source in ExpenseCurrencySource] == ['ACCOUNT_PRIMARY']
    with pytest.raises(ValidationError):
        ExpenseResponse(id=1, **BODY, filename='manual', currency='EUR', currency_source='RECEIPT_VERIFIED')
