import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from api_app import app
from api_auth import issue_api_token
import api_expense_service as service
import db


class ExpenseCreateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patcher = patch.object(db, 'DB_PATH', str(self.root / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (?,?,?,?)',
                             (uid, str(uid), 'Test', 'unused'))
        db.set_account_currency(1, 'EUR')
        self.body = dict(merchant='Shop', category='clothing', total=12.5, date='2026-09-23')
        self.headers = {'Authorization': 'Bearer ' + issue_api_token(1)['access_token']}
        self.client = self.enterContext(TestClient(app))

    def post(self, body=None, headers=None):
        return self.client.post('/expenses?user_id=2', json=self.body if body is None else body,
                                headers=self.headers if headers is None else headers)

    def test_service_fields_ownership_and_normalization(self):
        result = service.create_api_expense(1, **dict(self.body, merchant=' Shop ', category='Одежда', total=12.456))
        row = db.get_user_expense(1, result.id)
        self.assertEqual((result.merchant, result.category, result.total), ('Shop', 'clothing', 12.46))
        self.assertEqual(result.filename, 'manual 2026-09-23')
        self.assertIsNone(row['file_hash'])
        self.assertIsNone(db.get_user_expense(2, result.id))

    def test_service_duplicate(self):
        service.create_api_expense(1, **self.body)
        with self.assertRaises(service.ExpenseDuplicateError):
            service.create_api_expense(1, **dict(self.body, category='other'))
        service.create_api_expense(1, **self.body, confirm_duplicate=True)
        service.create_api_expense(2, **self.body)
        self.assertEqual(len(db.get_user_expenses(1)), 2)
        self.assertEqual(len(db.get_user_expenses(2)), 1)

    def test_service_validation(self):
        for change in ({'merchant': ' '}, {'category': ''}, {'category': 'Custom'}, {'category': None},
                       {'total': -1}, {'total': 0}, {'total': .009}, {'total': float('inf')},
                       {'total': float('nan')}, {'date': None}, {'date': '2026-02-31'}):
            with self.subTest(change=change), self.assertRaises(service.ExpenseValidationError):
                service.create_api_expense(1, **dict(self.body, **change))
        self.assertEqual(len(db.get_user_expenses(1)), 0)

    def test_api_contract_and_arguments(self):
        with patch('api_expense_service.create_api_expense', wraps=service.create_api_expense) as create:
            response = self.post()
            create.assert_called_once_with(1, **self.body, confirm_duplicate=False)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), dict(self.body, id=response.json()['id'], filename='manual 2026-09-23', currency='EUR', currency_source='ACCOUNT_PRIMARY'))

    def test_api_duplicate(self):
        self.assertEqual(self.post().status_code, 201)
        response = self.post()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {'detail': 'Possible duplicate expense'})
        self.assertEqual(self.post(dict(self.body, confirm_duplicate=True)).status_code, 201)
        self.assertEqual(len(db.get_user_expenses(1)), 2)

    def test_auth_extras_and_validation(self):
        with patch('api_expense_service.create_api_expense') as create:
            for headers in ({}, {'Authorization': 'Bearer invalid'}):
                self.assertEqual(self.post(headers=headers).status_code, 401)
            for field in ('id', 'user_id', 'filename', 'file_hash', 'feedback', 'path'):
                self.assertEqual(self.post(dict(self.body, **{field: 'untrusted'})).status_code, 422)
            create.assert_not_called()
        for change in ({'merchant': ''}, {'category': 'Custom'}, {'total': -1}, {'date': 'invalid'}):
            self.assertEqual(self.post(dict(self.body, **change)).status_code, 422)

    def test_no_feedback_memory_or_pending(self):
        memory = self.root / 'merchant_memory.db'
        memory.write_bytes(b'unchanged memory marker')
        with patch('merchant_memory.save_correction', side_effect=AssertionError('No memory')), \
             patch('merchant_memory.backfill', side_effect=AssertionError('No backfill')), \
             patch('db.create_api_pending_receipt', side_effect=AssertionError('No pending')):
            service.create_api_expense(1, **self.body)
            self.assertEqual(self.post(dict(self.body, total=20)).status_code, 201)
        with closing(db.get_connection()) as conn:
            for table in ('expense_feedback', 'api_pending_receipts'):
                self.assertEqual(conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 0)
        self.assertEqual(memory.read_bytes(), b'unchanged memory marker')
