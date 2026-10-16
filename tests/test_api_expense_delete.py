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


class ApiExpenseDeleteTests(unittest.TestCase):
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
        self.eid = db.add_expense(1, '2026-09-22', 'Shop', 'clothing', 12, 'receipt.jpg', file_hash='hash')
        self.file = self.root / 'users' / '1' / 'receipt.jpg'
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b'image')
        self.client = self.enterContext(TestClient(api_app.app))

    def delete(self, eid=None, uid=1, headers=None, **kwargs):
        return self.client.request('DELETE', f'/expenses/{self.eid if eid is None else eid}',
            headers=self.headers[uid] if headers is None else headers, **kwargs)

    def test_receipt_and_untrusted_inputs(self):
        with patch('api_expense_service.delete_api_expense', wraps=service.delete_api_expense) as delete:
            response = self.delete(params={'user_id': 2, 'path': '/private'},
                json={'user_id': 2, 'filename': 'other.jpg', 'path': '/private', 'file_hash': 'fake', 'cleanup': False})
            delete.assert_called_once_with(1, self.eid, self.file.parent)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok', 'expense_deleted': True, 'file_deleted': True})
        self.assertIsNone(db.get_user_expense(1, self.eid))
        self.assertFalse(self.file.exists())

    def test_manual(self):
        eid = db.add_expense(1, '2026-09-22', 'Manual', 'other', 1, 'manual 2026-09-22')
        response = self.delete(eid)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok', 'expense_deleted': True, 'file_deleted': None})

    def test_partial_cleanup(self):
        with patch('pathlib.Path.unlink', side_effect=PermissionError('private/path')):
            response = self.delete()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'partial', 'expense_deleted': True, 'file_deleted': False})
        self.assertIsNone(db.get_user_expense(1, self.eid))
        self.assertTrue(self.file.exists())

    def test_not_found(self):
        for response in (self.delete(uid=2), self.delete(eid=999)):
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {'detail': 'Expense not found'})
        self.assertTrue(self.file.exists())
        self.assertIsNotNone(db.get_user_expense(1, self.eid))

    def test_typed_and_internal_errors(self):
        for error, status, detail in (
            (service.ExpenseUpdateConflictError('private'), 409, 'Expense was modified concurrently'),
            (service.ExpenseValidationError('private/path'), 422, 'Invalid expense deletion request'),
            (RuntimeError('private/hash'), 500, 'Expense deletion failed'),
        ):
            with self.subTest(status=status), patch('api_expense_service.delete_api_expense', side_effect=error):
                response = self.delete()
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json(), {'detail': detail})

    def test_auth(self):
        for headers in ({}, {'Authorization': 'Bearer invalid'}):
            with patch('api_expense_service.delete_api_expense') as delete:
                response = self.delete(headers=headers)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers['www-authenticate'], 'Bearer')
                delete.assert_not_called()

    def test_endpoint_only_delegates(self):
        with patch('api_expense_service.delete_api_expense', return_value=service.ExpenseDeletionResult(True, False)), \
             patch('db.sync_user_expenses', side_effect=AssertionError('No direct DB write')), \
             patch('db.delete_api_pending_receipt', side_effect=AssertionError('No journal delete')), \
             patch('db.complete_api_pending_confirmation', side_effect=AssertionError('No journal update')), \
             patch('merchant_memory.save_correction', side_effect=AssertionError('No memory write')), \
             patch('pathlib.Path.unlink', side_effect=AssertionError('No direct cleanup')):
            response = self.delete()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok', 'expense_deleted': True, 'file_deleted': False})
