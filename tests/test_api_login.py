import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import db
from api_app import app
from api_auth import resolve_api_token, hash_api_token


class ApiLoginTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        db.register_user('Test', 'test-password', 'test@example.com')
        self.uid = db.authenticate('test@example.com', 'test-password')['id']
        self.client = self.enterContext(TestClient(app))

    def login(self, email='test@example.com', password='test-password'):
        return self.client.post('/auth/login', json={'email': email, 'password': password})

    def test_valid_login_contract_and_hash_only_storage(self):
        response = self.login(' TEST@EXAMPLE.COM ')
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(set(payload), {'access_token', 'token_type', 'expires_in'})
        self.assertEqual(payload['token_type'], 'bearer')
        self.assertEqual(payload['expires_in'], 86400)
        token = payload['access_token']
        self.assertEqual(resolve_api_token(token), self.uid)
        with closing(db.get_connection()) as conn:
            row = dict(conn.execute('SELECT * FROM api_sessions').fetchone())
            password_hash = conn.execute('SELECT password_hash FROM users').fetchone()[0]
        self.assertEqual(row['token_hash'], hash_api_token(token))
        self.assertNotIn(token, str(row))
        self.assertNotIn(password_hash, response.text)
        self.assertNotIn('test-password', response.text)

    def test_wrong_password_and_unknown_email_identical(self):
        responses = [self.login(password='wrong'), self.login(email='unknown@example.com')]
        for response in responses:
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json(), {'detail': 'Invalid email or password'})
            self.assertEqual(response.headers['www-authenticate'], 'Bearer')
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM api_sessions').fetchone()[0], 0)

    def test_legacy_username_uses_email(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE users SET username=? WHERE id=?', ('legacy-name', self.uid))
        response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(resolve_api_token(response.json()['access_token']), self.uid)
        self.assertEqual(self.login(email='legacy-name').status_code, 401)
        self.assertIsNotNone(db.authenticate('legacy-name', 'test-password'))

    def test_ambiguous_legacy_emails_rejected(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute("INSERT INTO users(username,name,email,password_hash) SELECT 'other','Other',email,password_hash FROM users WHERE id=?", (self.uid,))
        self.assertEqual(self.login().status_code, 401)

    def test_rate_limit_isolated_from_streamlit(self):
        for email in ('test@example.com', 'unknown@example.com'):
            for _ in range(10):
                self.assertTrue(db.allow_auth_attempt('api_login', email, 10, 900))
            self.assertEqual(self.login(email=' ' + email.upper() + ' ').status_code, 429)
        self.assertTrue(db.allow_auth_attempt('login', 'test@example.com', 10, 900))
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM api_sessions').fetchone()[0], 0)

    def test_health(self):
        response = self.client.get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})
