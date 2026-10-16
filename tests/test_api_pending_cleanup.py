import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import db
import receipt_service
from api_receipt_lifecycle import cleanup_expired_api_pending_receipts


class PendingCleanupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.storage = self.root / 'storage'
        self.storage.mkdir()
        patcher = patch.object(db, 'DB_PATH', str(self.root / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (?,?,?,?)',
                             (uid, str(uid), 'Test', 'unused'))

    def create(self, pid, state='pending', expiry='2020-01-01', uid=1, relative=None):
        filename = pid + '.jpg'
        path = self.storage / filename
        path.write_bytes(b'image')
        db.create_api_pending_receipt(uid, pid, filename, relative or filename, pid, '{}', '{}', expiry)
        db.transition_api_pending_receipt(uid, pid, 'pending', state)
        return path

    def test_expired_pending_cancelling_and_missing(self):
        files = [self.create('pending'), self.create('retry', state='cancelling'), self.create('missing')]
        files[-1].unlink()
        result = cleanup_expired_api_pending_receipts(1, self.storage)
        self.assertEqual((result.cleaned, result.failed), (3, 0))
        self.assertEqual(db.list_user_api_pending_receipts(1), [])
        self.assertTrue(all(not path.exists() for path in files))

    def test_failure_continues_and_can_retry(self):
        bad = self.create('a-bad')
        good = self.create('b-good')
        cancel = receipt_service.cancel_receipt
        def fail_one(uid, path, filename):
            if path == bad:
                raise PermissionError('blocked')
            return cancel(uid, path, filename)
        with patch('receipt_service.cancel_receipt', side_effect=fail_one):
            result = cleanup_expired_api_pending_receipts(1, self.storage)
        self.assertEqual((result.cleaned, result.failed), (1, 1))
        self.assertEqual(db.get_api_pending_receipt(1, 'a-bad')['state'], 'cancelling')
        self.assertTrue(bad.exists())
        self.assertFalse(good.exists())
        result = cleanup_expired_api_pending_receipts(1, self.storage)
        self.assertEqual((result.cleaned, result.failed), (1, 0))

    def test_escape_and_symlink(self):
        outside = self.root / 'outside.jpg'
        outside.write_bytes(b'keep')
        (self.storage / 'link.jpg').symlink_to(outside)
        for pid, relative in [('traversal', '../outside.jpg'), ('absolute', str(outside)), ('symlink', 'link.jpg')]:
            self.create(pid, relative=relative)
        with patch('receipt_service.cancel_receipt') as cancel:
            result = cleanup_expired_api_pending_receipts(1, self.storage)
            cancel.assert_not_called()
        self.assertEqual((result.cleaned, result.failed), (0, 3))
        self.assertEqual(outside.read_bytes(), b'keep')
        self.assertEqual(len(db.list_user_api_pending_receipts(1)), 3)

    def test_excluded_states_and_ownership(self):
        files = [self.create('fresh', expiry='2099-01-01'), self.create('confirming', state='confirming'),
                 self.create('confirmed', state='confirmed'), self.create('foreign', uid=2)]
        before = db.list_user_api_pending_receipts(1) + db.list_user_api_pending_receipts(2)
        result = cleanup_expired_api_pending_receipts(1, self.storage)
        self.assertEqual((result.cleaned, result.failed), (0, 0))
        self.assertEqual(db.list_user_api_pending_receipts(1) + db.list_user_api_pending_receipts(2), before)
        self.assertTrue(all(path.exists() for path in files))

    def test_confirm_race_is_not_cleaned(self):
        path = self.create('race')
        transition = db.transition_api_pending_receipt
        def racing(uid, pid, expected, new):
            transition(uid, pid, 'pending', 'confirming')
            return transition(uid, pid, expected, new)
        with patch('db.transition_api_pending_receipt', side_effect=racing), patch('receipt_service.cancel_receipt') as cancel:
            result = cleanup_expired_api_pending_receipts(1, self.storage)
            cancel.assert_not_called()
        self.assertEqual((result.cleaned, result.failed), (0, 1))
        self.assertTrue(path.exists())
        self.assertEqual(db.get_api_pending_receipt(1, 'race')['state'], 'confirming')

    def test_expense_file_is_preserved(self):
        path = self.create('linked')
        db.add_expense(1, '2026-09-23', 'Shop', 'other', 10, path.name)
        result = cleanup_expired_api_pending_receipts(1, self.storage)
        self.assertEqual((result.cleaned, result.failed), (1, 0))
        self.assertTrue(path.exists())
        self.assertEqual(len(db.get_user_expenses(1)), 1)
