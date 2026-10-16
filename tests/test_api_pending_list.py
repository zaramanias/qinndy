import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from api_app import app
from api_auth import issue_api_token
import db


class ApiPendingListTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        storage_patch = patch('api_app._RECEIPT_STORAGE_ROOT', Path(folder.name) / 'users')
        storage_patch.start()
        self.addCleanup(storage_patch.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2, 3):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (?,?,?,?)',
                             (uid, str(uid), 'Test', 'unused'))
        self.headers = {uid: {'Authorization': 'Bearer ' + issue_api_token(uid)['access_token']} for uid in (1, 2, 3)}
        self.analysis = {'receipt': {'merchant': 'Shop', 'category': 'groceries', 'total': 12.5, 'date': '2026-09-23'},
            'context': {'language': 'es', 'country': 'ES'}, 'merchant_lookup_status': 'found',
            'merchant_sources': ['https://example.com']}
        self.client = self.enterContext(TestClient(app))

    def create(self, pid, uid=1, state='pending', expiry='2099-01-01', created='2026-09-23T00:00:00+00:00'):
        db.create_api_pending_receipt(uid, pid, 'private.jpg', 'private/path.jpg', pid,
            json.dumps(dict(self.analysis['receipt'], merchant='Secret prediction')),
            json.dumps(self.analysis), expiry)
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE api_pending_receipts SET state=?,created_at=? WHERE id=? AND user_id=?',
                         (state, created, pid, uid))

    def get(self, uid=1):
        return self.client.get('/receipts/pending?user_id=2', headers=self.headers[uid])

    def test_single_snapshot_without_file_or_analysis(self):
        self.create('one')
        with patch('receipt_service.analyze_receipt', side_effect=AssertionError('No analysis')), \
             patch('receipt_service.recognize_receipt', side_effect=AssertionError('No OCR')), \
             patch('pathlib.Path.open', side_effect=AssertionError('No file read')), \
             patch('pathlib.Path.read_bytes', side_effect=AssertionError('No file read')):
            response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{'pending_receipt_id': 'one', 'analysis': self.analysis,
            'duplicate_status': None, 'duplicate_reason': None}])

    def test_order_ownership_and_filtering_without_cleanup(self):
        self.create('older', created='2026-09-22T00:00:00+00:00')
        self.create('a')
        self.create('b')
        self.create('foreign', uid=2)
        self.create('expired', expiry='2020-01-01')
        for state in ('confirming', 'cancelling', 'confirmed'):
            self.create(state, state=state)
        before = db.list_user_api_pending_receipts(1)
        self.assertEqual(len(before), 7)  # DB helper does not apply business filters.
        for _ in range(2):
            response = self.get()
            self.assertEqual(response.status_code, 200)
            self.assertEqual([row['pending_receipt_id'] for row in response.json()], ['b', 'a', 'older'])
        self.assertEqual([row['pending_receipt_id'] for row in self.get(2).json()], ['foreign'])
        self.assertEqual(db.list_user_api_pending_receipts(1), [row for row in before if row['id'] != 'expired'])

    def test_empty(self):
        response = self.get(3)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_auth_and_public_health(self):
        for headers in ({}, {'Authorization': 'Bearer invalid'}):
            with patch('api_receipt_lifecycle.list_api_pending_receipts') as listing:
                response = self.client.get('/receipts/pending', headers=headers)
                self.assertEqual(response.status_code, 401)
                listing.assert_not_called()
        response = self.client.get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})
