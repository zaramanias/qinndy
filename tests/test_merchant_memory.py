import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

import db
import merchant_memory as memory
from receipt_models import ReceiptContext, ReceiptResult
from receipt_service import confirm_receipt, prepare_receipt, ReceiptAnalysis


class MerchantMemoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / 'merchant_memory.db'
        patcher = patch.object(db, 'DB_PATH', str(self.folder / 'expenses.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        db.register_user('Test', 'test-pass', 'test@example.com')
        self.uid = db.authenticate('test@example.com', 'test-pass')['id']
        self.prediction = ReceiptResult('C&A Modas SLU', 'other', 10, '2026-09-20')
        self.final = ReceiptResult('C&A', 'clothing', 10, '2026-09-20')

    def test_rules_survive_deletion_and_are_personal(self):
        confirm_receipt(self.uid, 'first.jpg', 'first', self.final, self.prediction)
        with closing(db.get_connection()) as conn, conn:
            conn.execute('DELETE FROM expense_feedback')
        self.assertEqual(memory.lookup_rule(self.uid, self.prediction.merchant, self.path)['merchant'], 'C&A')
        confirm_receipt(self.uid, 'second.jpg', 'second', self.final, self.prediction, confirm_duplicate=True)
        with closing(db.get_connection()) as conn, conn:
            conn.execute('DELETE FROM expenses')
        self.assertIsNone(memory.lookup_rule(self.uid + 1, self.prediction.merchant, self.path))
        with patch('receipt_service.analyze_receipt', return_value=ReceiptAnalysis(self.prediction, None, (), context=ReceiptContext())):
            pending = prepare_receipt(self.uid, self.folder, b'next', '.jpg')
        self.assertEqual(pending.analysis.receipt.merchant, 'C&A')
        self.assertEqual(pending.prediction.merchant, 'C&A Modas SLU')
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM merchant_rules').fetchone()[0], 1)

    def test_backfill_is_once_and_corrections_update(self):
        db.add_expense(self.uid, '2026-09-20', 'C&A', 'clothing', 10, 'old',
                       feedback=('C&A Modas SLU', 'C&A', 'other', 'clothing', 10, 10, '2026-09-20', '2026-09-20'))
        memory.backfill(db.DB_PATH, self.path)
        memory.backfill(db.DB_PATH, self.path)
        memory.save_correction(self.uid, self.prediction, ReceiptResult('New', 'clothing', 10, '2026-09-20'), self.path)
        memory.backfill(db.DB_PATH, self.path)
        self.assertEqual(memory.lookup_rule(self.uid, self.prediction.merchant, self.path)['merchant'], 'New')
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM merchant_rules').fetchone()[0], 1)

    def test_personal_global_system_priority(self):
        self.assertEqual(memory.lookup_rule(self.uid, 'NIKE', self.path), {'merchant': 'NIKE', 'category': 'clothing'})
        memory.init_memory(self.path)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("INSERT INTO merchant_rules(scope,match_name,normalized_name,canonical_name,category,source) VALUES ('global','NIKE','nike','Global Nike','sports','test')")
        self.assertEqual(memory.lookup_rule(self.uid, 'NIKE', self.path)['merchant'], 'Global Nike')
        memory.save_correction(self.uid, ReceiptResult('NIKE', 'clothing', 1, None), ReceiptResult('My Nike', 'sports', 1, None), self.path)
        self.assertEqual(memory.lookup_rule(self.uid, 'NIKE', self.path)['merchant'], 'My Nike')
