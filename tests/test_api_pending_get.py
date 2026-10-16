import json
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import api_app
import db
from api_auth import issue_api_token


class ApiPendingGetTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        patcher = patch('db.DB_PATH', str(self.folder / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (?,?,?,?)',
                             (uid, str(uid), 'Test', 'unused'))
        self.headers = {'Authorization': 'Bearer ' + issue_api_token(1)['access_token']}
        self.other_headers = {'Authorization': 'Bearer ' + issue_api_token(2)['access_token']}
        self.client = self.enterContext(TestClient(api_app.app))
        self.analysis = {
            'receipt': {'merchant': 'Shop', 'category': 'clothing', 'total': 12.5, 'date': '2026-09-22'},
            'context': {'language': 'es', 'country': 'ES'},
            'merchant_lookup_status': 'found', 'merchant_sources': ['https://example.com'],
        }
        prediction = dict(self.analysis['receipt'], merchant='Original', category='other')
        self.file = self.folder / 'private.jpg'
        self.file.write_bytes(b'not a real image')
        db.create_api_pending_receipt(1, 'opaque', self.file.name, self.file.name, 'private-hash',
            json.dumps(prediction), json.dumps(self.analysis),
            (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat())
        # Any accidental analysis or receipt-file read must fail the test.
        for target in ('receipt_service.analyze_receipt', 'receipt_service.recognize_receipt',
                       'pathlib.Path.read_bytes', 'pathlib.Path.open'):
            mock = patch(target, side_effect=AssertionError('No receipt file access or analysis allowed'))
            mock.start()
            self.addCleanup(mock.stop)

    def get(self, pending_id='opaque', headers=None):
        return self.client.get('/receipts/pending/' + pending_id + '?user_id=1',
                               headers=self.headers if headers is None else headers)

    def assert_unavailable(self, response):
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {'detail': 'Pending receipt not found'})

    def test_owner_snapshot_safe_contract(self):
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'pending_receipt_id': 'opaque', 'analysis': self.analysis,
            'duplicate_status': None, 'duplicate_reason': None})

    def test_foreign_and_unknown_identical(self):
        self.assert_unavailable(self.get(headers=self.other_headers))
        self.assert_unavailable(self.get('unknown'))

    def test_expired_is_not_deleted(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE api_pending_receipts SET expires_at=? WHERE id=?',
                         ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), 'opaque'))
        self.assert_unavailable(self.get())
        self.assertIsNotNone(db.get_api_pending_receipt(1, 'opaque'))
        self.assertTrue(self.file.exists())

    def test_non_pending_states_are_unavailable(self):
        for state in ('confirming', 'cancelling', 'confirmed'):
            with self.subTest(state=state):
                with closing(db.get_connection()) as conn, conn:
                    conn.execute('UPDATE api_pending_receipts SET state=? WHERE id=?', (state, 'opaque'))
                self.assert_unavailable(self.get())
                self.assertEqual(db.get_api_pending_receipt(1, 'opaque')['state'], state)
                self.assertTrue(self.file.exists())

    def test_auth_required_before_lifecycle(self):
        for headers in ({}, {'Authorization': 'Bearer invalid'}, {'Authorization': 'Basic invalid'}):
            with self.subTest(headers=headers), patch('api_receipt_lifecycle.get_api_pending_receipt') as get:
                response = self.get(headers=headers)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json(), {'detail': 'Invalid or expired authentication'})
                self.assertEqual(response.headers['WWW-Authenticate'], 'Bearer')
                get.assert_not_called()

    def test_health_public(self):
        response = self.client.get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})
