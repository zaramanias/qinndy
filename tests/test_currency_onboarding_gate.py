"""HTTP enforcement over disposable synthetic accounts; no real providers/OCR."""
from contextlib import closing
import json
from unittest.mock import Mock

import pytest

import api_app
import db
from receipt_models import ReceiptContext, ReceiptResult
from receipt_service import ReceiptAnalysis, PreparedReceipt
from tests.test_account_currency import account_db, client, headers

BODY = dict(merchant='Synthetic Market', category='groceries', total=3, date='2030-02-04')
ERROR = {'detail': {'code': 'CURRENCY_SELECTION_REQUIRED',
                    'message': 'Select a primary currency to continue.'}}


def assert_gate(response):
    assert response.status_code == 403
    assert response.json() == ERROR
    assert 'retry-after' not in response.headers


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr('assistant_foundation.intent_provider.urlopen',
                        Mock(side_effect=AssertionError('network forbidden')))
    monkeypatch.setattr('receipt_service.lookup_merchant',
                        Mock(side_effect=AssertionError('lookup forbidden')))


def test_manual_missing_then_selected(client, monkeypatch):
    auth = headers()
    with monkeypatch.context() as blocked:
        create = Mock(side_effect=AssertionError('no persistence'))
        blocked.setattr('api_expense_service.create_api_expense', create)
        assert_gate(client.post('/expenses', headers=auth, json=BODY))
        create.assert_not_called()
    assert db.get_user_expenses(1).empty
    assert client.put('/account/currency', headers=auth, json={'currency': 'GBP'}).status_code == 200
    r = client.post('/expenses', headers=auth, json=BODY)
    assert r.status_code == 201
    row = db.get_user_expense(1, r.json()['id'])
    assert (row['currency'], row['currency_source']) == ('GBP', 'ACCOUNT_PRIMARY')


@pytest.fixture
def pending(client, tmp_path, monkeypatch):
    import api_receipt_lifecycle as lifecycle
    root = tmp_path / 'receipts'
    monkeypatch.setattr(api_app, '_RECEIPT_STORAGE_ROOT', root)
    owner_root = root / '1'
    owner_root.mkdir(parents=True)
    image = owner_root / 'synthetic.jpg'
    image.write_bytes(b'invented image')
    receipt = ReceiptResult(**BODY)
    analysis = ReceiptAnalysis(receipt, None, (), ReceiptContext())
    prepared = PreparedReceipt(str(image), image.name, 'synthetic-hash', analysis, receipt)
    monkeypatch.setattr('receipt_service.prepare_receipt', Mock(return_value=prepared))
    snapshot = lifecycle.prepare_api_receipt(1, owner_root, b'invented image', '.jpg')
    return snapshot.pending_receipt_id, owner_root


def test_confirm_rejects_before_effects_and_retries(client, pending, monkeypatch):
    pid, _ = pending
    url = f'/receipts/pending/{pid}/confirm'
    auth = headers()
    before = dict(db.get_api_pending_receipt(1, pid))
    with monkeypatch.context() as blocked:
        effects = []
        for target in ('db.claim_api_pending_confirmation', 'db.add_expense',
                       'assistant_foundation.writer.save',
                       'receipt_service.update_receipt_merchant_memory'):
            effect = Mock(side_effect=AssertionError('no confirmation side effects'))
            blocked.setattr(target, effect)
            effects.append(effect)
        for _ in range(2):
            assert_gate(client.post(url, headers=auth, json=BODY))
        for effect in effects:
            effect.assert_not_called()
    assert dict(db.get_api_pending_receipt(1, pid)) == before
    assert db.get_user_expenses(1).empty
    assert client.get(f'/receipts/pending/{pid}', headers=auth).status_code == 200
    assert client.put('/account/currency', headers=auth, json={'currency': 'EUR'}).status_code == 200
    r = client.post(url, headers=auth, json=BODY)
    assert r.status_code == 200 and r.json()['status'] == 'ok'
    assert client.post(url, headers=auth, json=BODY).json() == r.json()
    assert len(db.get_user_expenses(1)) == 1
    row = db.get_user_expense(1, int(db.get_user_expenses(1).iloc[0]['id']))
    assert row['currency'] == 'EUR' and row['currency_source'] == 'ACCOUNT_PRIMARY'


@pytest.mark.parametrize('recovering', [False, True])
def test_saved_legacy_confirmation_replay_and_recovery(client, pending, recovering):
    import api_receipt_lifecycle as lifecycle
    pid, root = pending
    # Simulate a pre-gate saved legacy confirmation, without selecting currency.
    saved = lifecycle.confirm_api_pending_receipt(1, pid, root, ReceiptResult(**BODY))
    if recovering:
        with closing(db.get_connection()) as conn, conn:
            conn.execute("UPDATE api_pending_receipts SET state='confirming',result_json=? WHERE id=?",
                         (json.dumps({'receipt': BODY, 'duplicate_purchase': False}), pid))
    assert client.get('/auth/me', headers=headers()).json()['primary_currency'] is None
    r = client.post(f'/receipts/pending/{pid}/confirm', headers=headers(), json=BODY)
    assert r.status_code == 200 and r.json() == saved
    assert len(db.get_user_expenses(1)) == 1
    assert db.get_user_expense(1, int(db.get_user_expenses(1).iloc[0]['id']))['currency'] is None


def test_assistant_gate_before_dependencies_admission_provider_tools(client, monkeypatch):
    import api_evidence_context
    reader = Mock(side_effect=AssertionError('no evidence execution'))
    # A plain function avoids FastAPI inspecting Mock's *args/**kwargs signature.
    def forbidden_reader():
        return reader()
    api_app.app.dependency_overrides[api_evidence_context.get_evidence_reader] = forbidden_reader
    try:
        effects = []
        for target in ('api_admission.admit_assistant', 'api_expense_assistant.create_provider',
                       'assistant_foundation.expense_assistant.ExpenseAssistant.ask'):
            effect = Mock(side_effect=AssertionError('no assistant execution'))
            monkeypatch.setattr(target, effect)
            effects.append(effect)
        assert_gate(client.post('/assistant/expenses', headers=headers(), json={'message': 'Сколько потратил?'}))
        reader.assert_not_called()
        for effect in effects:
            effect.assert_not_called()
    finally:
        api_app.app.dependency_overrides.pop(api_evidence_context.get_evidence_reader)


def test_selected_assistant_and_unselected_product(client, monkeypatch):
    from assistant_foundation.intent_provider import ProviderFailure
    expense = Mock(side_effect=ProviderFailure('offline'))
    product = Mock(side_effect=ProviderFailure('offline'))
    monkeypatch.setattr('api_expense_assistant.create_provider', expense)
    monkeypatch.setattr('api_product_assistant.create_provider', product)
    assert client.post('/assistant/product', headers=headers(), json={'message': 'milk'}).status_code == 503
    product.assert_called_once()
    db.set_account_currency(1, 'EUR')
    assert client.post('/assistant/expenses', headers=headers(), json={'message': 'Подведи мои итоги'}).status_code == 503
    expense.assert_called_once()


def test_legacy_reads_edits_deletes_and_first_selection(client):
    eid = db.add_expense(1, BODY['date'], BODY['merchant'], 'groceries', 3, 'manual legacy')
    auth = headers()
    assert client.get('/expenses', headers=auth).json()[0]['currency'] is None
    r = client.patch(f'/expenses/{eid}', headers=auth, json={'total': 4})
    assert r.status_code == 200 and r.json()['currency'] is None
    assert client.get(f'/expenses/{eid}/receipt', headers=auth).status_code == 404
    assert client.put('/account/currency', headers=auth, json={'currency': 'EUR'}).status_code == 200
    assert db.get_user_expense(1, eid)['currency'] is None
    # A second legacy account can delete before ever choosing a currency.
    other = db.add_expense(2, BODY['date'], BODY['merchant'], 'groceries', 3, 'manual legacy')
    assert client.delete(f'/expenses/{other}', headers=headers(2)).status_code == 200


@pytest.mark.parametrize('endpoint,body', [('/expenses', BODY),
    ('/receipts/pending/missing/confirm', BODY), ('/assistant/expenses', {'message': 'total'})])
def test_auth_remains_401(client, endpoint, body):
    assert client.post(endpoint, json=body).status_code == 401


@pytest.mark.parametrize('account', [None, 'read_error', 'invalid_currency'])
@pytest.mark.parametrize('kind', ['manual', 'confirm', 'assistant'])
def test_account_errors_not_missing_currency(client, pending, monkeypatch, account, kind):
    auth = headers()
    if account == 'read_error':
        monkeypatch.setattr(db, 'get_user_by_id', Mock(side_effect=RuntimeError('private details')))
    else:
        monkeypatch.setattr(db, 'get_user_by_id', lambda uid: None if account is None else {'primary_currency': 'ZZZ'})
    url, body = {
        'manual': ('/expenses', BODY),
        'confirm': (f'/receipts/pending/{pending[0]}/confirm', BODY),
        'assistant': ('/assistant/expenses', {'message': 'total'}),
    }[kind]
    r = client.post(url, headers=auth, json=body)
    assert r.status_code == (401 if account is None else 503)
    assert 'CURRENCY_SELECTION_REQUIRED' not in r.text and 'private details' not in r.text


def test_prepare_endpoints_remain_available_without_currency(client, tmp_path, monkeypatch):
    from collections import namedtuple
    from tests.test_mobile_ocr import payload
    monkeypatch.setattr(api_app, '_RECEIPT_STORAGE_ROOT', tmp_path / 'users')
    monkeypatch.setattr('api_admission.disk_usage', lambda path:
        namedtuple('usage', 'total used free')(100 * 1024**3, 20 * 1024**3, 80 * 1024**3))
    monkeypatch.setattr('ocr.server_ocr_available', lambda: True)
    receipt = ReceiptResult(**BODY)
    analysis = ReceiptAnalysis(receipt, None, (), ReceiptContext())
    monkeypatch.setattr('receipt_service.analyze_receipt', Mock(return_value=analysis))
    auth = headers()
    upload = {'file': ('synthetic.jpg', b'invented image', 'image/jpeg')}
    assert client.post('/receipts/analyze', headers=auth, files=upload).status_code == 200
    for index, endpoint in enumerate(('/receipts/prepare', '/receipts/prepare-ocr')):
        image = tmp_path / 'users' / '1' / f'synthetic-{index}.jpg'
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(b'invented image')
        prepared = PreparedReceipt(str(image), image.name, f'synthetic-hash-{index}', analysis, receipt)
        monkeypatch.setattr('receipt_service.prepare_receipt', Mock(return_value=prepared))
        kwargs = {'data': {'ocr': json.dumps(payload())}} if endpoint.endswith('-ocr') else {}
        r = client.post(endpoint, headers=auth, files=upload, **kwargs)
        assert r.status_code == 201
        pid = r.json()['pending_receipt_id']
        assert client.get('/receipts/pending', headers=auth).status_code == 200
        assert client.get(f'/receipts/pending/{pid}', headers=auth).status_code == 200
        assert client.delete(f'/receipts/pending/{pid}', headers=auth).status_code == 200
    assert db.get_user_by_id(1)['primary_currency'] is None


def test_preflight_currency_is_not_the_insert_authority(client, monkeypatch):
    import api_expense_service
    db.set_account_currency(1, 'EUR')
    create = api_expense_service.create_api_expense
    def intervening_change(uid, **kwargs):
        db.set_account_currency(uid, 'GBP')
        return create(uid, **kwargs)
    monkeypatch.setattr(api_expense_service, 'create_api_expense', intervening_change)
    r = client.post('/expenses', headers=headers(), json=BODY)
    assert r.status_code == 201
    assert (r.json()['currency'], r.json()['currency_source']) == ('GBP', 'ACCOUNT_PRIMARY')


def test_unsaved_stale_recovery_still_requires_currency(client, pending, monkeypatch):
    pid, _ = pending
    journal = json.dumps({'receipt': BODY, 'duplicate_purchase': False,
                          'claim_id': 'synthetic-old', 'claimed_at': '2000-01-01T00:00:00+00:00'})
    assert db.claim_api_pending_confirmation(1, pid, journal)
    replace = Mock(side_effect=AssertionError('must not reclaim'))
    monkeypatch.setattr(db, 'replace_api_pending_confirmation_claim', replace)
    assert_gate(client.post(f'/receipts/pending/{pid}/confirm', headers=headers(), json=BODY))
    replace.assert_not_called()
    assert db.get_api_pending_receipt(1, pid)['result_json'] == journal
    assert db.get_user_expenses(1).empty


def test_assistant_history_does_not_bypass_currency_gate(client, monkeypatch):
    reader = Mock(side_effect=AssertionError('must not read evidence'))
    provider = Mock(side_effect=AssertionError('must not create provider'))
    monkeypatch.setattr('assistant_foundation.evidence_reader.EvidenceReader._from_authenticated_user', reader)
    monkeypatch.setattr('api_expense_assistant.create_provider', provider)
    response = client.post('/assistant/expenses', headers=headers(), json={
        'message':'А в прошлом месяце?',
        'history':[{'role':'user','content':'Сколько я потратил?'}],
    })
    assert_gate(response)
    reader.assert_not_called()
    provider.assert_not_called()
