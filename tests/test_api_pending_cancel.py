import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from fastapi.testclient import TestClient
import api_app
import api_receipt_lifecycle as lifecycle
import db
import receipt_service
from api_auth import issue_api_token


class ApiPendingCancelTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.root = self.folder / 'users' / '1'
        self.root.mkdir(parents=True)
        for target, value in [('db.DB_PATH', str(self.folder / 'test.db')),
                              ('api_app._RECEIPT_STORAGE_ROOT', self.root.parent)]:
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (?,?,?,?)',
                             (uid, str(uid), 'Test', 'unused'))
        self.headers = {'Authorization': 'Bearer ' + issue_api_token(1)['access_token']}
        self.other_headers = {'Authorization': 'Bearer ' + issue_api_token(2)['access_token']}
        self.client = self.enterContext(TestClient(api_app.app, raise_server_exceptions=False))
        self.file = self.root / 'receipt.jpg'
        self.file.write_bytes(b'image')
        db.create_api_pending_receipt(1, 'opaque', self.file.name, self.file.name, 'hash', '{}', '{}',
            (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat())
        blocker = patch('receipt_service.confirm_receipt', side_effect=AssertionError('No confirm'))
        self.confirm = blocker.start()
        self.addCleanup(blocker.stop)

    def delete(self, pending_id='opaque', headers=None):
        return self.client.delete('/receipts/pending/' + pending_id + '?user_id=1',
            headers=self.headers if headers is None else headers)

    def unavailable(self, response):
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {'detail': 'Pending receipt not found'})

    def test_owner_cleanup_and_repeated_cancel(self):
        with patch('receipt_service.cancel_receipt', wraps=receipt_service.cancel_receipt) as cleanup:
            response = self.delete()
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'status': 'ok'})
            self.unavailable(self.delete())
            cleanup.assert_called_once_with(1, self.file.resolve(), self.file.name)
        self.assertFalse(self.file.exists())
        self.assertIsNone(db.get_api_pending_receipt(1, 'opaque'))
        self.confirm.assert_not_called()

    def test_foreign_and_unknown(self):
        with patch('receipt_service.cancel_receipt') as cleanup:
            self.unavailable(self.delete(headers=self.other_headers))
            self.unavailable(self.delete('unknown'))
            cleanup.assert_not_called()
        self.assertTrue(self.file.exists())
        self.assertEqual(db.get_api_pending_receipt(1, 'opaque')['state'], 'pending')

    def test_auth(self):
        for headers in ({}, {'Authorization': 'Bearer invalid'}):
            with patch('api_receipt_lifecycle.cancel_api_pending_receipt') as cancel:
                self.assertEqual(self.delete(headers=headers).status_code, 401)
                cancel.assert_not_called()

    def test_unavailable_states(self):
        for state in ('confirming', 'confirmed', 'cancelling'):
            with self.subTest(state=state), closing(db.get_connection()) as conn, conn:
                conn.execute('UPDATE api_pending_receipts SET state=?', (state,))
            with patch('receipt_service.cancel_receipt') as cleanup:
                self.unavailable(self.delete())
                cleanup.assert_not_called()
            self.assertTrue(self.file.exists())

    def test_expired_can_cancel(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE api_pending_receipts SET expires_at=?',
                         ((datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),))
        self.assertEqual(self.delete().status_code, 200)
        self.assertFalse(self.file.exists())
        self.assertIsNone(db.get_api_pending_receipt(1, 'opaque'))

    def test_missing_file(self):
        self.file.unlink()
        self.assertEqual(self.delete().status_code, 200)
        self.assertIsNone(db.get_api_pending_receipt(1, 'opaque'))

    def test_cleanup_error_keeps_cancelling(self):
        with patch('receipt_service.cancel_receipt', side_effect=OSError('private path')) as cleanup:
            response = self.delete()
            self.assertEqual(response.status_code, 500)
            self.assertNotIn('private path', response.text)
            self.unavailable(self.delete())
            cleanup.assert_called_once()
        self.assertEqual(db.get_api_pending_receipt(1, 'opaque')['state'], 'cancelling')
        self.assertTrue(self.file.exists())

    def test_escape_and_symlink_rejected(self):
        outside = self.folder / 'outside.jpg'
        outside.write_bytes(b'keep')
        (self.root / 'link.jpg').symlink_to(outside)
        for relative in ('../../outside.jpg', str(outside), 'link.jpg'):
            with self.subTest(path=relative):
                with closing(db.get_connection()) as conn, conn:
                    conn.execute('UPDATE api_pending_receipts SET relative_path=?', (relative,))
                with patch('receipt_service.cancel_receipt') as cleanup:
                    self.unavailable(self.delete())
                    cleanup.assert_not_called()
                self.assertEqual(outside.read_bytes(), b'keep')
                self.assertEqual(db.get_api_pending_receipt(1, 'opaque')['state'], 'pending')

    def test_parallel_cancel_only_one_cleanup(self):
        barrier = Barrier(2)
        lookup = db.get_api_pending_receipt
        def concurrent_lookup(*args):
            row = lookup(*args)
            barrier.wait(timeout=5)
            return row
        with patch('db.get_api_pending_receipt', side_effect=concurrent_lookup), \
             patch('receipt_service.cancel_receipt', wraps=receipt_service.cancel_receipt) as cleanup, \
             ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(lifecycle.cancel_api_pending_receipt, 1, 'opaque', self.root)
                       for _ in range(2)]
            self.assertEqual(sorted(f.result(timeout=10) for f in futures), [False, True])
            cleanup.assert_called_once()
        self.assertFalse(self.file.exists())
        self.assertIsNone(db.get_api_pending_receipt(1, 'opaque'))
