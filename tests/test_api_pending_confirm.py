import json
from datetime import datetime, timezone
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import api_app
import api_receipt_lifecycle as lifecycle
import db
from api_auth import issue_api_token
from receipt_models import ReceiptResult


class ApiPendingConfirmTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        for target, value in [('db.DB_PATH', str(self.root / 'test.db')),
                              ('api_app._RECEIPT_STORAGE_ROOT', self.root / 'users')]:
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (?,?,?,?)',
                             (uid, str(uid), 'Test', 'unused'))
        db.set_account_currency(1, 'EUR')
        self.headers = {'Authorization': 'Bearer ' + issue_api_token(1)['access_token']}
        self.other = {'Authorization': 'Bearer ' + issue_api_token(2)['access_token']}
        self.file = self.root / 'users' / '1' / 'private.jpg'
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b'image')
        prediction = {'merchant': 'Original', 'category': 'other', 'total': 10, 'date': None}
        analysis = {'receipt': prediction, 'context': {'language': 'es', 'country': 'ES'},
                    'merchant_lookup_status': None, 'merchant_sources': []}
        db.create_api_pending_receipt(1, 'opaque', self.file.name, self.file.name, 'private-hash',
            json.dumps(prediction), json.dumps(analysis), '2099-01-01T00:00:00+00:00')
        self.body = {'merchant': 'Mercadona', 'category': 'groceries', 'total': 12.5, 'date': '2026-09-22'}
        self.client = self.enterContext(TestClient(api_app.app))
        for target in ('receipt_service.analyze_receipt', 'receipt_service.recognize_receipt'):
            patcher = patch(target, side_effect=AssertionError('No OCR or analysis'))
            patcher.start()
            self.addCleanup(patcher.stop)

    def post(self, body=None, headers=None, pid='opaque'):
        return self.client.post('/receipts/pending/' + pid + '/confirm?user_id=999',
            json=self.body if body is None else body, headers=self.headers if headers is None else headers)

    def test_success_replay_and_conflict(self):
        with patch('api_receipt_lifecycle.confirm_api_pending_receipt',
                   wraps=lifecycle.confirm_api_pending_receipt) as confirm:
            response = self.post()
            self.assertEqual(response.status_code, 200)
            expected = {'status': 'ok', 'duplicate_purchase': False, 'receipt': self.body}
            self.assertEqual(response.json(), expected)
            confirm.assert_called_once_with(1, 'opaque', self.file.parent, ReceiptResult(**self.body), confirm_duplicate=False, enforce_account_currency=True)
        self.assertEqual(self.post().json(), expected)
        self.assertEqual(self.post().status_code, 200)
        different = self.post(dict(self.body, total=20))
        self.assertEqual(different.status_code, 409)
        self.assertEqual(different.json(), {'detail': 'Pending receipt already confirmed with different data'})
        self.assertEqual(len(db.get_user_expenses(1)), 1)
        with closing(db.get_connection()) as conn:
            feedback = conn.execute('SELECT * FROM expense_feedback').fetchall()
        self.assertEqual(len(feedback), 1)
        self.assertEqual(feedback[0]['predicted_merchant'], 'Original')
        self.assertEqual(feedback[0]['final_merchant'], 'Mercadona')
        self.assertTrue(self.file.exists())
        self.assertEqual(db.get_api_pending_receipt(1, 'opaque')['state'], 'confirmed')

    def test_duplicate_warning(self):
        db.add_expense(1, self.body['date'], 'Mercadona', 'groceries', 12.5, 'manual')
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['duplicate_purchase'])

    def test_ownership_and_unavailable(self):
        for response in (self.post(headers=self.other), self.post(pid='unknown')):
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {'detail': 'Pending receipt not found'})
        for field, value in [('expires_at', '2020-01-01'), ('state', 'cancelling'),
                             ('relative_path', '../outside.jpg')]:
            with self.subTest(field=field):
                with closing(db.get_connection()) as conn, conn:
                    conn.execute('UPDATE api_pending_receipts SET expires_at=?,state=?,relative_path=?',
                                 ('2099-01-01', 'pending', self.file.name))
                    conn.execute(f'UPDATE api_pending_receipts SET {field}=?', (value,))
                response = self.post()
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json(), {'detail': 'Pending receipt not found'})
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE api_pending_receipts SET relative_path=?', (self.file.name,))
        self.file.unlink()
        self.assertEqual(self.post().status_code, 404)

    def test_in_progress(self):
        db.claim_api_pending_confirmation(1, 'opaque', json.dumps({'receipt': self.body, 'claim_id': 'fresh', 'claimed_at': datetime.now(timezone.utc).isoformat()}))
        response = self.post()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {'detail': 'Pending receipt confirmation in progress'})

    def test_auth_and_extra_fields_reject_before_lifecycle(self):
        with patch('api_receipt_lifecycle.confirm_api_pending_receipt') as confirm:
            for headers in ({}, {'Authorization': 'Bearer invalid'}):
                self.assertEqual(self.post(headers=headers).status_code, 401)
            for field in ('user_id', 'prediction', 'file_hash', 'path', 'filename', 'unexpected'):
                with self.subTest(field=field):
                    self.assertEqual(self.post(dict(self.body, **{field: 'untrusted'})).status_code, 422)
            confirm.assert_not_called()

    def test_invalid_domain_fields(self):
        for change in ({'merchant': ' '}, {'category': ''}, {'category': 'unknown'},
                       {'total': 0}, {'total': -1}, {'date': '2026-02-31'}, {'date': None}):
            with self.subTest(change=change):
                response = self.post(dict(self.body, **change))
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json(), {'detail': 'Invalid receipt fields'})
        self.assertEqual(db.get_api_pending_receipt(1, 'opaque')['state'], 'pending')
        self.assertEqual(len(db.get_user_expenses(1)), 0)

    def test_internal_errors_are_safe(self):
        for error in (RuntimeError('private/path/hash'), ValueError('internal DB problem'),
                      lifecycle.ReceiptConfirmationJournalError('secret')):
            with self.subTest(error=error), patch('api_receipt_lifecycle.confirm_api_pending_receipt', side_effect=error):
                response = self.post()
                self.assertEqual(response.status_code, 500)
                self.assertEqual(response.json(), {'detail': 'Receipt confirmation failed'})

    def add_synthetic_item_source(self):
        lines = ['SYNTHETIC MARKET', 'Cant Articulo Importe EUROS',
                 '2 ARROZ SINTETICO 12,50', 'TOTAL 12,50']
        row = db.get_api_pending_receipt(1, 'opaque')
        analysis = json.loads(row['analysis_json'])
        analysis['item_source'] = {'source': 'receipt-ocr-v1', 'lines': lines,
                                   'raw_ocr': '\n'.join(lines)}
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE api_pending_receipts SET analysis_json=? WHERE id=?',
                         (json.dumps(analysis), 'opaque'))
        return analysis['item_source']

    def test_items_disabled_preserves_ocr_confirmation(self):
        self.add_synthetic_item_source()
        with patch.dict('os.environ', {'QINNDY_ASSISTANT_ITEMS_ENABLED': '0'}), \
             patch('assistant_foundation.migrations.ready', side_effect=AssertionError('disabled needs no schema')), \
             patch('assistant_foundation.writer.save') as writer:
            response = self.post()
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self.post().json(), response.json())
            writer.assert_not_called()
        self.assertEqual(len(db.get_user_expenses(1)), 1)

    def test_manual_expense_unaffected_by_unready_items(self):
        with patch.dict('os.environ', {'QINNDY_ASSISTANT_ITEMS_ENABLED': '1'}), \
             patch('assistant_foundation.migrations.ready', side_effect=AssertionError('manual needs no schema')):
            response = self.client.post('/expenses', headers=self.headers, json=self.body)
            self.assertEqual(response.status_code, 201)
        self.assertEqual(len(db.get_user_expenses(1)), 1)

    def test_receipt_without_item_source_unaffected(self):
        with patch.dict('os.environ', {'QINNDY_ASSISTANT_ITEMS_ENABLED': '1'}), \
             patch('assistant_foundation.migrations.ready', side_effect=AssertionError('no item evidence')):
            self.assertEqual(self.post().status_code, 200)

    def test_items_unavailable_error_payload_is_safe(self):
        error = db.ReceiptItemsUnavailableError('PRIVATE_SCHEMA_LEDGER_PATH')
        with patch('api_receipt_lifecycle.confirm_api_pending_receipt', side_effect=error):
            for _ in range(2):
                response = self.post()
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json(), {'detail': 'Receipt confirmation temporarily unavailable. Please retry.'})
                self.assertEqual(response.headers['Retry-After'], '60')
                self.assertNotIn('PRIVATE_SCHEMA_LEDGER_PATH', response.text)
