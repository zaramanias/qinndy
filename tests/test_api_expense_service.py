import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import db
import merchant_memory
from receipt_models import ReceiptResult
from api_expense_service import (update_api_expense, ExpenseNotFoundError,
                                 ExpenseValidationError, ExpenseUpdateConflictError)


class ApiExpenseServiceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patcher = patch.object(db, 'DB_PATH', str(self.root / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (?,?,?,?)',
                             (uid, str(uid), 'Test', 'unused'))
        self.eid = db.add_expense(1, '2026-09-22', 'Shop', 'clothing', 12.5, 'receipt.jpg',
            file_hash='hash', feedback=('Original', 'Shop', 'other', 'clothing', 10, 12.5, None, '2026-09-22'))
        self.before = db.get_user_expense(1, self.eid)

    def test_merchant_only_preserves_server_fields(self):
        result = update_api_expense(1, self.eid, merchant=' New shop ')
        self.assertEqual(result.merchant, 'New shop')
        expected = dict(self.before, company='New shop')
        self.assertEqual(db.get_user_expense(1, self.eid), expected)
        self.assertEqual(result.id, self.eid)
        self.assertEqual(result.filename, 'receipt.jpg')
        for field in ('filename', 'file_hash', 'prediction', 'feedback', 'path'):
            with self.assertRaises(TypeError):
                update_api_expense(1, self.eid, **{field: 'untrusted'})

    def test_category_total_date(self):
        result = update_api_expense(1, self.eid, category='Продукты / Супермаркет',
                                    total=22.456, date='2026-09-21')
        self.assertEqual((result.category, result.total, result.date), ('groceries', 22.46, '2026-09-21'))
        self.assertEqual(result.merchant, 'Shop')
        row = db.get_user_expense(1, self.eid)
        self.assertEqual(row['file_hash'], 'hash')
        self.assertEqual(row['filename'], 'receipt.jpg')

    def test_ownership_and_unknown(self):
        for uid, eid in ((2, self.eid), (1, 999)):
            with self.assertRaises(ExpenseNotFoundError):
                update_api_expense(uid, eid, merchant='Intruder')
        self.assertEqual(db.get_user_expense(1, self.eid), self.before)

    def test_empty_and_invalid_updates(self):
        for changes in ({}, {'date': None}, {'date': '2026-02-31'}, {'total': 0},
                        {'total': float('nan')}, {'merchant': ' '}, {'category': None}):
            with self.subTest(changes=changes), self.assertRaises(ExpenseValidationError):
                update_api_expense(1, self.eid, **changes)
        self.assertEqual(db.get_user_expense(1, self.eid), self.before)

    def test_custom_category_and_negative_amount(self):
        result = update_api_expense(1, self.eid, category=' My custom category ', total=-3.456)
        self.assertEqual(result.category, 'My custom category')
        self.assertEqual(result.total, -3.46)

    def test_real_optimistic_conflict(self):
        sync = db.sync_user_expenses
        def concurrent_edit(uid, updated, original):
            # A competing writer modifies the row after the service's server read.
            with closing(db.get_connection()) as conn, conn:
                conn.execute('UPDATE expenses SET company=? WHERE id=? AND user_id=?',
                             ('Concurrent', self.eid, 1))
            return sync(uid, updated, original)
        with patch('db.sync_user_expenses', side_effect=concurrent_edit):
            with self.assertRaises(ExpenseUpdateConflictError):
                update_api_expense(1, self.eid, total=50)
        row = db.get_user_expense(1, self.eid)
        self.assertEqual(row['company'], 'Concurrent')
        self.assertEqual(row['amount'], 12.5)

    def test_feedback_memory_files_and_journal_unchanged(self):
        memory_path = self.root / 'merchant_memory.db'
        merchant_memory.save_correction(1, ReceiptResult('Original', 'other', 10, None),
            ReceiptResult('Shop', 'clothing', 12.5, '2026-09-22'), path=memory_path)
        memory_bytes = memory_path.read_bytes()
        image = self.root / 'receipt.jpg'
        image.write_bytes(b'original image')
        db.create_api_pending_receipt(1, 'pending', 'receipt.jpg', 'receipt.jpg', 'hash', '{}', '{}', '2099-01-01')
        db.claim_api_pending_confirmation(1, 'pending', '{"receipt": {}}')
        db.complete_api_pending_confirmation(1, 'pending', '{"receipt": {}}', '{"status":"ok"}')
        journal = db.get_api_pending_receipt(1, 'pending')
        with closing(db.get_connection()) as conn:
            feedback = [dict(row) for row in conn.execute('SELECT * FROM expense_feedback')]
        update_api_expense(1, self.eid, merchant='Changed', category='home', total=20, date='2026-09-23')
        with closing(db.get_connection()) as conn:
            self.assertEqual([dict(row) for row in conn.execute('SELECT * FROM expense_feedback')], feedback)
        self.assertEqual(memory_path.read_bytes(), memory_bytes)
        self.assertEqual(image.read_bytes(), b'original image')
        self.assertEqual(db.get_api_pending_receipt(1, 'pending'), journal)
