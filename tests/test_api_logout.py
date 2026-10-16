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


class ApiLogoutTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,email,name,password_hash) VALUES (?,?,?,?,?)',
                             (uid, str(uid), str(uid) + '@example.com', 'Test', 'unused-hash'))
        self.token = issue_api_token(1)['access_token']
        self.client = self.enterContext(TestClient(app))

    def test_logout_only_current_session(self):
        same_user_token = issue_api_token(1)['access_token']
        other_user_token = issue_api_token(2)['access_token']
        response = self.client.post('/auth/logout', headers={'Authorization': 'bearer   ' + self.token})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})
        self.assertEqual(self.client.get('/auth/me', headers={'Authorization': 'Bearer ' + self.token}).status_code, 401)
        for token, uid in ((same_user_token, 1), (other_user_token, 2)):
            response = self.client.get('/auth/me', headers={'Authorization': 'Bearer ' + token})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['id'], uid)
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM api_sessions').fetchone()[0], 2)

    def assert_unauthorized(self, headers):
        response = self.client.post('/auth/logout', headers=headers)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {'detail': 'Invalid or expired authentication'})
        self.assertEqual(response.headers['www-authenticate'], 'Bearer')

    def test_missing_malformed_invalid(self):
        self.assert_unauthorized({})
        for value in ('Bearer unknown', 'Basic ' + self.token, 'Bearer', 'Bearer ' + self.token + ' extra'):
            self.assert_unauthorized({'Authorization': value})
        self.assertEqual(self.client.get('/auth/me', headers={'Authorization': 'Bearer ' + self.token}).status_code, 200)

    def test_expired(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE api_sessions SET expires_at=?',
                         ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),))
        self.assert_unauthorized({'Authorization': 'Bearer ' + self.token})

    def test_body_cannot_supply_token(self):
        response = self.client.post('/auth/logout', json={'token': self.token, 'user_id': 1})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get('/auth/me', headers={'Authorization': 'Bearer ' + self.token}).status_code, 200)

    def test_health_public(self):
        response = self.client.get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})
