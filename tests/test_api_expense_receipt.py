import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import api_app
import api_expense_service as service
import db
from api_auth import issue_api_token


class ApiExpenseReceiptTests(unittest.TestCase):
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
        self.headers = {uid: {'Authorization': 'Bearer ' + issue_api_token(uid)['access_token']} for uid in (1, 2)}
        self.storage = self.root / 'users' / '1'
        self.storage.mkdir(parents=True)
        self.client = self.enterContext(TestClient(api_app.app))

    def expense(self, filename):
        return db.add_expense(1, '2026-09-22', 'Shop', 'clothing', 12, filename)

    def get(self, eid, uid=1, headers=None, **kwargs):
        return self.client.get(f'/expenses/{eid}/receipt',
                               headers=self.headers[uid] if headers is None else headers, **kwargs)

    def test_formats_and_read_only(self):
        for extension, mime in (('JPG', 'image/jpeg'), ('jpeg', 'image/jpeg'), ('png', 'image/png'), ('webp', 'image/webp')):
            filename = 'receipt.' + extension
            content = b'receipt image ' + extension.encode()
            (self.storage / filename).write_bytes(content)
            eid = self.expense(filename)
            with closing(db.get_connection()) as conn:
                before = list(conn.iterdump())
            with patch.object(service, 'get_api_expense_receipt', wraps=service.get_api_expense_receipt) as fetch:
                response = self.get(eid, params={'user_id': 2, 'filename': 'other.jpg', 'path': '/private'})
                fetch.assert_called_once_with(1, eid, self.storage)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, content)
            self.assertEqual(response.headers['content-type'], mime)
            self.assertEqual(response.headers['content-disposition'], 'inline')
            self.assertNotIn(str(self.root), str(response.headers) + response.text)
            with closing(db.get_connection()) as conn:
                self.assertEqual(list(conn.iterdump()), before)

    def test_not_found(self):
        eid = self.expense('missing.jpg')
        for expense_id, uid in ((eid, 2), (9999, 1), (eid, 1), (self.expense('manual 2026-09-22'), 1)):
            response = self.get(expense_id, uid)
            self.assertEqual((response.status_code, response.json()), (404, {'detail': 'Receipt image not found'}))

    def test_unsafe_and_unsupported_never_read(self):
        outside = self.root / 'outside.jpg'
        outside.write_bytes(b'private external content')
        (self.storage / 'link.jpg').symlink_to(outside)
        (self.storage / 'secret.txt').write_text('private text')
        for filename in ('../../outside.jpg', str(outside), 'link.jpg', 'secret.txt', 'receipt.heic'):
            eid = self.expense(filename)
            with patch.object(Path, 'read_bytes', side_effect=AssertionError('must not read')):
                response = self.get(eid)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {'detail': 'Receipt image not found'})
        self.assertEqual(outside.read_bytes(), b'private external content')

    def test_auth_before_service(self):
        for headers in ({}, {'Authorization': 'Bearer invalid'}):
            with patch.object(service, 'get_api_expense_receipt') as fetch:
                self.assertEqual(self.get(1, headers=headers).status_code, 401)
                fetch.assert_not_called()

    def test_internal_error_safe(self):
        with patch.object(service, 'get_api_expense_receipt', side_effect=OSError('/private/secret')):
            response = self.get(1)
        self.assertEqual((response.status_code, response.json()),
                         (500, {'detail': 'Receipt image could not be retrieved'}))

    def test_service_typed_missing(self):
        with self.assertRaises(service.ReceiptImageNotFoundError):
            service.get_api_expense_receipt(1, 999, self.storage)

    def test_confirm_duplicate_contract_auth_and_explicit_override(self):
        import json
        from dataclasses import asdict
        from receipt_models import ReceiptResult, ReceiptContext
        from receipt_service import ReceiptAnalysis
        db.set_account_currency(1, 'EUR')
        final = ReceiptResult('Shop', 'clothing', 12, '2026-09-22')
        analysis = ReceiptAnalysis(final, None, (), ReceiptContext())
        (self.storage / 'fresh.jpg').write_bytes(b'new photograph')
        db.create_api_pending_receipt(1, 'fresh-pending', 'fresh.jpg', 'fresh.jpg', 'fresh-hash',
            json.dumps(asdict(final)), json.dumps(asdict(analysis)), '2099-01-01')
        self.expense('previous.jpg')
        url = '/receipts/pending/fresh-pending/confirm'
        payload = asdict(final)
        with patch('assistant_foundation.writer.save') as writer:
            self.assertEqual(self.client.post(url, json=payload).status_code, 401)
            self.assertEqual(self.client.post(url, json=payload, headers=self.headers[2]).status_code, 404)
            for bad in ('true', 1, None):
                self.assertEqual(self.client.post(url, json={**payload, 'confirm_duplicate': bad},
                                 headers=self.headers[1]).status_code, 422)
            warning = self.client.post(url, json=payload, headers=self.headers[1])
            self.assertEqual(warning.status_code, 200)
            self.assertEqual(warning.json(), {'status': 'duplicate_candidate',
                'duplicate_purchase': True, 'receipt': payload, 'duplicate_reason': 'insufficient_identity'})
            self.assertEqual(len(db.get_user_expenses(1)), 1)
            writer.assert_not_called()
            self.assertEqual(db.get_api_pending_receipt(1, 'fresh-pending')['state'], 'pending')
            saved = self.client.post(url, json={**payload, 'confirm_duplicate': True}, headers=self.headers[1])
            self.assertEqual(saved.status_code, 200)
            self.assertEqual(saved.json()['status'], 'ok')
            for retry in (payload, {**payload, 'confirm_duplicate': True}):
                self.assertEqual(self.client.post(url, json=retry, headers=self.headers[1]).json(), saved.json())
            self.assertEqual(len(db.get_user_expenses(1)), 2)
