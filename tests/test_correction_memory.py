import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import db
from receipt_models import ReceiptContext, ReceiptResult
from receipt_service import ReceiptAnalysis, prepare_receipt, confirm_receipt


class CorrectionMemoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        db_patch = patch.object(db, 'DB_PATH', str(self.folder / 'test.db'))
        db_patch.start()
        self.addCleanup(db_patch.stop)
        db.init_db()
        for name in ('one', 'two'):
            db.register_user(name, 'test-pass', name + '@example.com')
        self.uid = db.authenticate('one@example.com', 'test-pass')['id']
        self.other = db.authenticate('two@example.com', 'test-pass')['id']
        self.prediction = ReceiptResult('CSA Modes SLU', 'other', 100, '2026-01-01')
        confirm_receipt(self.uid, 'old.jpg', 'old-hash',
                        ReceiptResult('C&A', 'clothing', 200, '2026-02-02'), self.prediction)

    def prepare(self, uid, merchant='CSA Modes SLU'):
        original = ReceiptResult(merchant, 'other', 12.5, '2026-09-20')
        with patch('receipt_service.analyze_receipt', return_value=ReceiptAnalysis(original, None, (), context=ReceiptContext())):
            pending = prepare_receipt(uid, self.folder, f'{uid}-{merchant}'.encode(), '.jpg')
        self.assertEqual(original.merchant, merchant)
        return pending

    def test_prefill_keeps_original_prediction_and_current_total_date(self):
        pending = self.prepare(self.uid)
        self.assertEqual(pending.analysis.receipt, ReceiptResult('C&A', 'clothing', 12.5, '2026-09-20'))
        self.assertEqual(pending.prediction, ReceiptResult('CSA Modes SLU', 'other', 12.5, '2026-09-20'))
        self.assertEqual(len(db.get_user_expenses(self.uid)), 1)
        confirm_receipt(self.uid, pending.filename, pending.file_hash, pending.analysis.receipt, pending.prediction)
        with closing(db.get_connection()) as conn:
            row = conn.execute('SELECT * FROM expense_feedback ORDER BY id DESC LIMIT 1').fetchone()
        self.assertEqual(row['predicted_merchant'], 'CSA Modes SLU')
        self.assertEqual(row['predicted_category'], 'other')
        self.assertEqual(row['final_merchant'], 'C&A')

    def test_user_isolation_and_unknown_merchant(self):
        for uid, merchant in [(self.other, 'CSA Modes SLU'), (self.uid, 'Unknown Shop')]:
            with self.subTest(uid=uid, merchant=merchant):
                pending = self.prepare(uid, merchant)
                self.assertEqual(pending.analysis.receipt, pending.prediction)

    def test_trim_case_and_latest_actual_correction(self):
        self.assertEqual(db.get_merchant_correction(self.uid, '  csa MODES slu  '),
                         {'merchant': 'C&A', 'category': 'clothing'})
        confirm_receipt(self.uid, 'unchanged.jpg', 'unchanged', self.prediction, self.prediction)
        self.assertEqual(db.get_merchant_correction(self.uid, 'CSA Modes SLU')['merchant'], 'C&A')
        confirm_receipt(self.uid, 'new.jpg', 'new',
                        ReceiptResult('C&A New', 'clothing', 100, '2026-01-01'), self.prediction)
        self.assertEqual(db.get_merchant_correction(self.uid, 'CSA Modes SLU')['merchant'], 'C&A New')

    def test_brand_variant_preserves_parser_prediction_in_feedback(self):
        pending = self.prepare(self.uid, 'C&A Modes SLU')
        self.assertEqual(pending.analysis.receipt, ReceiptResult('C&A', 'clothing', 12.5, '2026-09-20'))
        self.assertEqual(pending.prediction.merchant, 'C&A Modes SLU')
        self.assertEqual(pending.prediction.category, 'other')
        confirm_receipt(self.uid, pending.filename, pending.file_hash, pending.analysis.receipt, pending.prediction)
        with closing(db.get_connection()) as conn:
            row = conn.execute('SELECT * FROM expense_feedback ORDER BY id DESC LIMIT 1').fetchone()
        self.assertEqual(row['predicted_merchant'], 'C&A Modes SLU')
        self.assertEqual(row['final_merchant'], 'C&A')

    def test_legal_suffix_variants(self):
        for name in (' csa   modes S.L.U. ', 'CSA Modes S. L.', 'CSA Modes SA',
                     'CSA Modes SL', 'c&a   modes S.L.U.', 'C&A S.A.'):
            with self.subTest(name=name):
                self.assertEqual(db.get_merchant_correction(self.uid, name),
                                 {'merchant': 'C&A', 'category': 'clothing'})

    def test_unrelated_names_do_not_match_brand(self):
        for name in ('CENTRO COMERCIAL EL SALER', 'VALENCIA SHOPPING CENTER',
                     'C&AB Modes SLU', 'Other C&A Modes SLU', 'C&A Unrelated Shop SL', ''):
            with self.subTest(name=name):
                self.assertIsNone(db.get_merchant_correction(self.uid, name))
        self.assertIsNone(db.get_merchant_correction(self.other, 'C&A Modes SLU'))
