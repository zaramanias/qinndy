import sqlite3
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


class ApiMeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid, name in [(1, 'Alice'), (2, 'Bob')]:
                conn.execute('INSERT INTO users(id,username,email,name,password_hash) VALUES (?,?,?,?,?)',
                             (uid, 'legacy-' + name, name.lower() + '@example.com', name, 'secret-hash'))
        self.token = issue_api_token(1)['access_token']
        self.client = self.enterContext(TestClient(app))

    def test_valid_user_and_safe_fields(self):
        response = self.client.get('/auth/me', headers={'Authorization': 'Bearer ' + self.token})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'id': 1, 'email': 'alice@example.com', 'name': 'Alice',
                                           'primary_currency': None, 'currency_selection_required': True,
                                           'currency_change_allowed': True})
        for secret in ('secret-hash', 'password_hash', 'access_token', self.token, 'legacy-Alice'):
            self.assertNotIn(secret, response.text)
        self.assertIsNone(db.get_user_by_id(999))

    def test_client_cannot_select_another_user(self):
        for uid, token, email in [(1, self.token, 'alice@example.com'),
                                  (2, issue_api_token(2)['access_token'], 'bob@example.com')]:
            response = self.client.get('/auth/me?user_id=' + str(3-uid),
                                       headers={'Authorization': 'Bearer ' + token, 'X-User-Id': str(3-uid)})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['id'], uid)
            self.assertEqual(response.json()['email'], email)

    def assert_unauthorized(self, headers):
        response = self.client.get('/auth/me', headers=headers)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {'detail': 'Invalid or expired authentication'})
        self.assertEqual(response.headers['www-authenticate'], 'Bearer')

    def test_missing_malformed_and_invalid(self):
        self.assert_unauthorized({})
        for value in ('Bearer unknown', 'Basic ' + self.token, 'Bearer', 'Bearer ' + self.token + ' extra'):
            self.assert_unauthorized({'Authorization': value})

    def test_expired(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE api_sessions SET expires_at=?',
                         ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),))
        self.assert_unauthorized({'Authorization': 'Bearer ' + self.token})

    def test_orphan_session_returns_401(self):
        # Simulate an inconsistent legacy DB; normal connections enforce cascade.
        with closing(sqlite3.connect(db.DB_PATH)) as conn, conn:
            conn.execute('DELETE FROM users WHERE id=1')
            self.assertEqual(conn.execute('SELECT count(*) FROM api_sessions').fetchone()[0], 1)
        self.assert_unauthorized({'Authorization': 'Bearer ' + self.token})

    def test_health_is_public(self):
        response = self.client.get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})
