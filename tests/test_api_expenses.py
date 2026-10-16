import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from api_app import app
from api_auth import issue_api_token
import db


class ApiExpensesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2, 3):
                conn.execute('INSERT INTO users(id,username,email,name,password_hash) VALUES (?,?,?,?,?)',
                             (uid, str(uid), str(uid) + '@example.com', 'Test', 'secret-hash'))
        self.first_id = db.add_expense(1, '2026-09-21', 'Mercadona', 'groceries', 12.5, 'receipt.jpg')
        self.second_id = db.add_expense(2, '2026-09-22', 'Private Shop', 'clothing', 99, 'private.jpg')
        self.tokens = {uid: issue_api_token(uid)['access_token'] for uid in (1, 2, 3)}
        self.client = self.enterContext(TestClient(app))

    def get(self, uid, query=''):
        return self.client.get('/expenses' + query, headers={'Authorization': 'Bearer ' + self.tokens[uid]})

    def test_only_current_user_and_exact_contract(self):
        response = self.get(1, '?user_id=2')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{'id': self.first_id, 'date': '2026-09-21',
                         'merchant': 'Mercadona', 'category': 'groceries', 'total': 12.5, 'filename': 'receipt.jpg', 'currency': None, 'currency_source': None}])
        for secret in ('password_hash', 'secret-hash', 'session', 'token', self.tokens[1], 'Private Shop'):
            self.assertNotIn(secret, response.text)
        other = self.get(2, '?user_id=1')
        self.assertEqual(other.status_code, 200)
        self.assertEqual([row['id'] for row in other.json()], [self.second_id])

    def test_empty_user(self):
        response = self.get(3)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_legacy_category_normalized_by_existing_db_logic(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE expenses SET category=? WHERE id=?', ('Одежда', self.first_id))
        self.assertEqual(self.get(1).json()[0]['category'], 'clothing')

    def test_missing_invalid_malformed(self):
        for headers in ({}, {'Authorization': 'Bearer unknown'}, {'Authorization': 'Basic ' + self.tokens[1]}):
            with patch('db.get_user_expenses') as fetch:
                response = self.client.get('/expenses', headers=headers)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json(), {'detail': 'Invalid or expired authentication'})
                self.assertEqual(response.headers['www-authenticate'], 'Bearer')
                fetch.assert_not_called()

    def test_expired(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE api_sessions SET expires_at=?',
                         ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),))
        response = self.get(1)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {'detail': 'Invalid or expired authentication'})

    def test_public_health(self):
        response = self.client.get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})
