import hashlib
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import api_auth
import db


class ApiAuthTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (1,?,?,?)',
                         ('test', 'Test', 'unused-test-hash'))
        app = FastAPI()
        @app.get('/protected')
        def protected(user_id: int = Depends(api_auth.get_current_user_id)):
            return {'user_id': user_id}
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_issue_hash_storage_and_ttl(self):
        before = datetime.now(timezone.utc)
        issued = api_auth.issue_api_token(1)
        after = datetime.now(timezone.utc)
        token = issued['access_token']
        self.assertIsInstance(token, str)
        self.assertGreaterEqual(len(token), 43)
        self.assertEqual(issued['expires_in'], 86400)
        self.assertEqual(api_auth.API_SESSION_TTL_SECONDS, 86400)
        with closing(db.get_connection()) as conn:
            row = dict(conn.execute('SELECT * FROM api_sessions').fetchone())
        self.assertEqual(row['token_hash'], hashlib.sha256(token.encode()).hexdigest())
        self.assertNotIn(token, str(row))
        expiry = datetime.fromisoformat(row['expires_at'])
        self.assertGreaterEqual(expiry, before + timedelta(hours=24))
        self.assertLessEqual(expiry, after + timedelta(hours=24))
        self.assertEqual(expiry.utcoffset(), timedelta(0))
        self.assertNotEqual(api_auth.issue_api_token(1)['access_token'], token)

    def test_resolve_and_revoke(self):
        token = api_auth.issue_api_token(1)['access_token']
        self.assertEqual(api_auth.resolve_api_token(token), 1)
        self.assertIsNone(api_auth.resolve_api_token('unknown-token'))
        api_auth.revoke_api_token(token)
        self.assertIsNone(api_auth.resolve_api_token(token))
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM api_sessions').fetchone()[0], 0)

    def test_valid_dependency_ignores_client_user_id(self):
        token = api_auth.issue_api_token(1)['access_token']
        for scheme in ('Bearer', 'bearer'):
            response = self.client.get('/protected?user_id=999', headers={'Authorization': scheme + ' ' + token})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'user_id': 1})

    def assert_unauthorized(self, headers):
        response = self.client.get('/protected', headers=headers)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {'detail': 'Invalid or expired authentication'})
        self.assertEqual(response.headers['www-authenticate'], 'Bearer')

    def test_missing_malformed_invalid_headers(self):
        token = api_auth.issue_api_token(1)['access_token']
        self.assert_unauthorized({})
        for value in ('', 'Bearer', 'Bearer ', 'Basic ' + token, 'Bearer unknown',
                      'Bearer ' + token + ' extra', 'Bearer ' + token + ',other'):
            with self.subTest(value=value.split(' ')[0]):
                self.assert_unauthorized({'Authorization': value})

    def test_expired_dependency_and_resolve(self):
        token = api_auth.issue_api_token(1)['access_token']
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE api_sessions SET expires_at=?',
                         ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),))
        self.assertIsNone(api_auth.resolve_api_token(token))
        self.assert_unauthorized({'Authorization': 'Bearer ' + token})
