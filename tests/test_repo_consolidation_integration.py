"""Offline current-chain regression: native OCR DTO through persisted Assistant evidence."""
import json
from collections import namedtuple
from datetime import date
from decimal import Decimal
import pytest

import db
import api_app
from api_auth import issue_api_token
from fastapi.testclient import TestClient
from assistant_foundation import migrations, writer
from assistant_foundation.expense_assistant import ExpenseAssistant


@pytest.mark.parametrize('schema', ['ready', 'unmigrated', 'wrong_ledger'])
def test_mobile_confirm_items_assistant_and_duplicate(tmp_path, monkeypatch, schema):
    monkeypatch.setattr(db, 'DB_PATH', str(tmp_path / 'test.sqlite'))
    monkeypatch.setattr(api_app, '_RECEIPT_STORAGE_ROOT', tmp_path / 'receipts')
    for flag in ('QINNDY_ASSISTANT_ITEMS_ENABLED', 'QINNDY_PRODUCT_IDENTITY_ENABLED'):
        monkeypatch.setenv(flag, '1')
    monkeypatch.setenv('QINNDY_DEFAULT_CURRENCY', 'EUR')
    def forbidden(*args, **kwargs):
        raise AssertionError('offline integration must not invoke OCR/provider')
    monkeypatch.setattr('receipt_service.lookup_merchant', forbidden)
    monkeypatch.setattr('receipt_service.recognize_receipt', forbidden)
    monkeypatch.setattr('api_admission.disk_usage', lambda path:
        namedtuple('usage', 'total used free')(100*1024**3, 20*1024**3, 80*1024**3))
    db.init_db()
    with db.get_connection() as conn:
        conn.execute("INSERT INTO users(id,username,name,password_hash) VALUES(1,'integration','Test','unused')")
        conn.commit()
        db.set_account_currency(1, 'EUR')
        assert not migrations.ready(conn)
        assert not writer.enabled(conn)
        if schema != 'unmigrated':
            migrations.migrate(conn)  # Isolated disposable test schema only.
            assert migrations.ready(conn)
            assert writer.enabled(conn)
        if schema == 'wrong_ledger':
            conn.execute("UPDATE assistant_schema_migrations SET checksum='invalid-test-checksum'")
        assert migrations.ready(conn) == (schema == 'ready')
        assert writer.enabled(conn) == (schema == 'ready')
    original_init = ExpenseAssistant.__init__
    def dated_init(self, calculations, provider, **kwargs):
        original_init(self, calculations, provider, today=date(2026, 10, 15))
    monkeypatch.setattr(ExpenseAssistant, '__init__', dated_init)
    class OfflineIntent:
        def interpret(self, text, *args):
            assert text == 'сколько я потратил в меркадоне?'
            from tests.test_expense_assistant_mvp import payload
            return payload(first_period=None, merchant_phrase='меркадоне')
    monkeypatch.setattr('api_expense_assistant.create_provider', OfflineIntent)
    monkeypatch.setattr('assistant_foundation.intent_provider.urlopen', forbidden)
    headers = {'Authorization': 'Bearer ' + issue_api_token(1)['access_token']}
    texts = ['Mercadona', '15/10/2026', 'Cant Articulo Importe EUROS',
             '2 LECHE ENTERA 3,00', 'TOTAL 3,00']
    ocr = dict(engine='apple-vision', platform='ios', raw_text='\n'.join(texts), lines=[
        dict(order=i, text=text, confidence=.95,
             bounding_box=dict(x=.1, y=.9-i*.1, width=.8, height=.03), tokens=[])
        for i, text in enumerate(texts)])
    with TestClient(api_app.app) as client:
        def prepare():
            return client.post('/receipts/prepare-ocr', headers=headers,
                data={'ocr': json.dumps(ocr)}, files={'file': ('r.jpg', b'integration-image', 'image/jpeg')})
        response = prepare()
        assert response.status_code == 201
        prepared = response.json()
        pid = prepared['pending_receipt_id']
        assert client.get('/receipts/pending/' + pid, headers=headers).status_code == 200
        receipt = prepared['analysis']['receipt']
        assert receipt['total'] == 3
        confirm = '/receipts/pending/' + pid + '/confirm'
        if schema != 'ready':
            with db.get_connection() as conn:
                before_schema = migrations.inventory(conn)
            # Failed attempts neither migrate nor strand the confirmation claim.
            with monkeypatch.context() as blocked:
                blocked.setattr(migrations, 'migrate', forbidden)
                for _ in range(2):
                    failed = client.post(confirm, headers=headers, json=receipt)
                    assert failed.status_code == 503
                    assert failed.json() == {'detail': 'Receipt confirmation temporarily unavailable. Please retry.'}
                    assert failed.headers['Retry-After'] == '60'
                    assert db.get_api_pending_receipt(1, pid)['state'] == 'pending'
                    assert client.get('/receipts/pending/' + pid, headers=headers).status_code == 200
                    with db.get_connection() as conn:
                        assert conn.execute('SELECT count(*) FROM expenses').fetchone()[0] == 0
                        assert conn.execute('SELECT count(*) FROM expense_feedback').fetchone()[0] == 0
                        assert migrations.inventory(conn) == before_schema
                        assert not migrations.ready(conn)
            # Explicit repair of this disposable test DB only, never runtime migration.
            with db.get_connection() as conn:
                if schema == 'unmigrated':
                    migrations.migrate(conn)
                else:
                    conn.execute('UPDATE assistant_schema_migrations SET checksum=?', (migrations.checksum(),))
                assert migrations.ready(conn)
        first = client.post(confirm, headers=headers, json=receipt)
        assert first.status_code == 200 and first.json()['status'] == 'ok'
        with db.get_connection() as conn:
            snapshot = conn.execute('SELECT currency,currency_source FROM expenses WHERE user_id=1').fetchone()
            assert tuple(snapshot) == ('EUR', 'ACCOUNT_PRIMARY')
        assert client.post(confirm, headers=headers, json=receipt).json() == first.json()
        tables = ('expenses', 'assistant_receipt_sources', 'assistant_parse_runs',
                  'assistant_receipt_items', 'assistant_item_quantities', 'assistant_receipt_coverage')
        def counts():
            with db.get_connection() as conn:
                existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                return {table: conn.execute('SELECT count(*) FROM ' + table).fetchone()[0]
                        if table in existing else None for table in tables}
        before_duplicate = counts()
        assert before_duplicate['expenses'] == 1
        for table in tables[1:]:
            assert before_duplicate[table] == 1
        assert prepare().status_code == 409
        assert counts() == before_duplicate
        def ask(message):
            response = client.post('/assistant/expenses', headers=headers, json={'message': message})
            assert response.status_code == 200, response.text
            result = response.json()
            assert result['status'] == 'ANSWERED'
            return result
        assert client.post('/assistant/expenses', json={'message': 'сколько молока я купил?'}).status_code == 401
        total = ask('сколько я потратил сегодня?')['data']['totals'][0]
        assert Decimal(total['value']) == 3
        assert (total['currency'], total['currency_source']) == ('EUR', 'ACCOUNT_PRIMARY')
        unspecified = client.post('/assistant/expenses', headers=headers,
            json={'message': 'сколько я потратил в меркадоне?'})
        assert unspecified.status_code == 200
        implicit = unspecified.json()
        assert implicit['status'] == 'ANSWERED'
        assert implicit['data']['filters']['merchant'] == 'mercadona'
        assert 'Mercadona' in implicit['answer']
        implicit_total = implicit['data']['totals'][0]
        assert Decimal(implicit_total['value']) == 3
        assert (implicit_total['currency'], implicit_total['currency_source']) == ('EUR', 'ACCOUNT_PRIMARY')
        assert implicit['data']['period'] == {
            'date_from': '2026-10-01', 'date_to_exclusive': '2026-10-16'}
        assert 'DEFAULT_CURRENT_MONTH_TO_DATE' in implicit['warnings']
        merchant = ask('сколько я потратил в меркадоне в этом месяце?')
        assert Decimal(merchant['data']['totals'][0]['value']) == 3
        assert 'Mercadona' in merchant['answer']
        comparison = ask('насколько больше я потратил в этом месяце чем в прошлом?')
        assert Decimal(comparison['data']['changes'][0]['difference']) == 3
        quantity = ask('сколько молока я купил?')
        assert quantity['tool'] == 'receipt_items'
        assert quantity['data']['quantities'] == [{'value': '2', 'unit': 'pcs'}]
        assert ask('сколько я потратил на молоко?')['data']['totals'][0]['value'] == '3.00'
        assert ask('где я покупал молоко?')['data']['merchants'] == ['Mercadona']
        assert counts() == before_duplicate
