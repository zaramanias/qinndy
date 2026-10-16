import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import db
import merchant_memory
from receipt_models import ReceiptResult
from api_expense_service import (delete_api_expense, ExpenseNotFoundError,
    ExpenseValidationError, ExpenseUpdateConflictError, ExpenseFileCleanupError)


class ExpenseDeleteServiceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.root = self.folder / 'storage'
        self.root.mkdir()
        patcher = patch.object(db, 'DB_PATH', str(self.folder / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (?,?,?,?)',
                             (uid, str(uid), 'Test', 'unused'))
        self.eid = db.add_expense(1, '2026-09-22', 'Shop', 'clothing', 12, 'receipt.jpg', file_hash='server-hash',
            feedback=('Original', 'Shop', 'other', 'clothing', 10, 12, None, '2026-09-22'))
        self.file = self.root / 'receipt.jpg'
        self.file.write_bytes(b'image')

    def test_receipt_cascade_memory_journal_and_order(self):
        memory = self.folder / 'merchant_memory.db'
        merchant_memory.save_correction(1, ReceiptResult('Original', 'other', 10, None),
            ReceiptResult('Shop', 'clothing', 12, '2026-09-22'), path=memory)
        before = memory.read_bytes()
        db.create_api_pending_receipt(1, 'opaque', 'receipt.jpg', 'receipt.jpg', 'server-hash', '{}', '{}', '2099-01-01')
        db.claim_api_pending_confirmation(1, 'opaque', '{}')
        db.complete_api_pending_confirmation(1, 'opaque', '{}', '{"status":"ok"}')
        journal = db.get_api_pending_receipt(1, 'opaque')
        unlink = Path.unlink
        def check_order(path, *args, **kwargs):
            self.assertIsNone(db.get_user_expense(1, self.eid))
            self.assertEqual(path, self.file)
            return unlink(path, *args, **kwargs)
        with patch('pathlib.Path.unlink', autospec=True, side_effect=check_order):
            result = delete_api_expense(1, self.eid, self.root)
        self.assertTrue(result.expense_deleted)
        self.assertTrue(result.file_deleted)
        self.assertFalse(self.file.exists())
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM expense_feedback').fetchone()[0], 0)
        self.assertEqual(memory.read_bytes(), before)
        self.assertEqual(db.get_api_pending_receipt(1, 'opaque'), journal)

    def test_manual_and_empty_filename(self):
        for filename in ('manual 2026-09-22', ''):
            eid = db.add_expense(1, '2026-09-22', 'Manual', 'other', 1, 'placeholder')
            with closing(db.get_connection()) as conn, conn:
                conn.execute('UPDATE expenses SET filename=? WHERE id=?', (filename, eid))
            result = delete_api_expense(1, eid, self.root)
            self.assertTrue(result.expense_deleted)
            self.assertIsNone(result.file_deleted)
        self.assertTrue(self.file.exists())

    def test_missing_file(self):
        self.file.unlink()
        result = delete_api_expense(1, self.eid, self.root)
        self.assertTrue(result.expense_deleted)
        self.assertFalse(result.file_deleted)

    def test_ownership_and_unknown(self):
        for uid, eid in ((2, self.eid), (1, 999)):
            with self.assertRaises(ExpenseNotFoundError):
                delete_api_expense(uid, eid, self.root)
        self.assertIsNotNone(db.get_user_expense(1, self.eid))
        self.assertTrue(self.file.exists())

    def test_path_escape(self):
        outside = self.folder / 'outside.jpg'
        outside.write_bytes(b'keep')
        (self.root / 'link.jpg').symlink_to(outside)
        for filename in ('../outside.jpg', str(outside), 'link.jpg'):
            with closing(db.get_connection()) as conn, conn:
                conn.execute('UPDATE expenses SET filename=? WHERE id=?', (filename, self.eid))
            with self.assertRaises(ExpenseValidationError):
                delete_api_expense(1, self.eid, self.root)
            self.assertIsNotNone(db.get_user_expense(1, self.eid))
            self.assertEqual(outside.read_bytes(), b'keep')

    def test_shared_filename_retained(self):
        other = db.add_expense(1, '2026-09-22', 'Other', 'other', 2, 'receipt.jpg', file_hash='other-hash')
        result = delete_api_expense(1, self.eid, self.root)
        self.assertFalse(result.file_deleted)
        self.assertTrue(self.file.exists())
        self.assertIsNotNone(db.get_user_expense(1, other))

    def test_conflict_preserves_file(self):
        sync = db.sync_user_expenses
        def concurrent(uid, updated, original):
            with closing(db.get_connection()) as conn, conn:
                conn.execute('UPDATE expenses SET amount=99 WHERE id=?', (self.eid,))
            return sync(uid, updated, original)
        with patch('db.sync_user_expenses', side_effect=concurrent):
            with self.assertRaises(ExpenseUpdateConflictError):
                delete_api_expense(1, self.eid, self.root)
        self.assertTrue(self.file.exists())
        self.assertEqual(db.get_user_expense(1, self.eid)['amount'], 99)

    def test_cleanup_failure_reports_db_success(self):
        with patch('pathlib.Path.unlink', side_effect=PermissionError('private path')):
            with self.assertRaises(ExpenseFileCleanupError) as error:
                delete_api_expense(1, self.eid, self.root)
        self.assertTrue(error.exception.result.expense_deleted)
        self.assertFalse(error.exception.result.file_deleted)
        self.assertIsNone(db.get_user_expense(1, self.eid))
        self.assertTrue(self.file.exists())
        with self.assertRaises(ExpenseNotFoundError):
            delete_api_expense(1, self.eid, self.root)
