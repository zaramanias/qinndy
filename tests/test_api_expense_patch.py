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


class ApiExpensePatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (?,?,?,?)',
                             (uid, str(uid), 'Test', 'unused'))
        self.eid = db.add_expense(1, '2026-09-22', 'Shop', 'clothing', 12.5, 'receipt.jpg', file_hash='hash',
            feedback=('Original', 'Shop', 'other', 'clothing', 10, 12.5, None, '2026-09-22'))
        self.headers = {uid: {'Authorization': 'Bearer ' + issue_api_token(uid)['access_token']} for uid in (1, 2)}
        self.client = self.enterContext(TestClient(app))

    def send(self, body, uid=1, eid=None, headers=None):
        return self.client.patch(f'/expenses/{self.eid if eid is None else eid}?user_id=2', json=body,
            headers=self.headers[uid] if headers is None else headers)

    def test_merchant_only_and_server_arguments(self):
        with patch('api_expense_service.update_api_expense', wraps=service.update_api_expense) as update:
            response = self.send({'merchant': 'Mercadona'})
            update.assert_called_once_with(1, self.eid, merchant='Mercadona')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'id': self.eid, 'date': '2026-09-22', 'merchant': 'Mercadona',
            'category': 'clothing', 'total': 12.5, 'filename': 'receipt.jpg', 'currency': None, 'currency_source': None})
        self.assertEqual(db.get_user_expense(1, self.eid)['file_hash'], 'hash')

    def test_multiple_fields_custom_and_negative(self):
        response = self.send({'category': 'Одежда', 'total': -3.456, 'date': '2026-09-21'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['category'], 'clothing')
        self.assertEqual(response.json()['total'], -3.46)
        self.assertEqual(response.json()['date'], '2026-09-21')
        self.assertEqual(response.json()['merchant'], 'Shop')
        response = self.send({'category': 'My custom category'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['category'], 'My custom category')

    def test_not_found_and_foreign(self):
        for response in (self.send({'merchant': 'X'}, uid=2), self.send({'merchant': 'X'}, eid=999)):
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), {'detail': 'Expense not found'})
        self.assertEqual(db.get_user_expense(1, self.eid)['company'], 'Shop')

    def test_empty_and_explicit_null(self):
        for body in ({}, {'merchant': None}, {'category': None}, {'total': None}, {'date': None}):
            with self.subTest(body=body), patch('api_expense_service.update_api_expense',
                                               wraps=service.update_api_expense) as update:
                response = self.send(body)
                update.assert_called_once_with(1, self.eid, **body)
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json(), {'detail': 'Invalid expense fields'})

    def test_extra_fields(self):
        for field in ('id', 'user_id', 'filename', 'file_hash', 'path', 'feedback', 'prediction', 'other'):
            with self.subTest(field=field), patch('api_expense_service.update_api_expense') as update:
                self.assertEqual(self.send({field: 'untrusted'}).status_code, 422)
                update.assert_not_called()

    def test_conflict(self):
        with patch('api_expense_service.update_api_expense', side_effect=service.ExpenseUpdateConflictError('private')):
            response = self.send({'total': 20})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {'detail': 'Expense was modified concurrently'})

    def test_auth(self):
        for headers in ({}, {'Authorization': 'Bearer invalid'}):
            with patch('api_expense_service.update_api_expense') as update:
                response = self.send({'total': 20}, headers=headers)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers['www-authenticate'], 'Bearer')
                update.assert_not_called()

    def test_no_feedback_or_memory_writes(self):
        with closing(db.get_connection()) as conn:
            before = [dict(row) for row in conn.execute('SELECT * FROM expense_feedback')]
        with patch('merchant_memory.save_correction', side_effect=AssertionError('No memory write')), \
             patch('merchant_memory.backfill', side_effect=AssertionError('No backfill')):
            self.assertEqual(self.send({'merchant': 'Changed'}).status_code, 200)
        with closing(db.get_connection()) as conn:
            self.assertEqual([dict(row) for row in conn.execute('SELECT * FROM expense_feedback')], before)
