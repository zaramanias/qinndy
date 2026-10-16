import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import db
import receipt_service
from ocr_layout import ReceiptLines
from receipt_models import ReceiptResult, ReceiptContext
from receipt_identity import extract, encode, classify, reliable_value
from api_receipt_lifecycle import prepare_api_receipt, confirm_api_pending_receipt


def observations(texts, confidence=0.99):
    return ReceiptLines(texts, geometry={'observations': [
        {'source_index': i, 'raw_text': text, 'text': text, 'confidence': confidence}
        for i, text in enumerate(texts)]})


def identity(number=None, time=None, confidence=0.99):
    texts = []
    if number is not None:
        texts.append('TICKET Nº: ' + number)
    if time is not None:
        texts.append('01/10/2026 ' + time)
    return encode(extract(observations(texts, confidence)))


class IdentityExtractionTests(unittest.TestCase):
    def test_literal_values_and_provenance(self):
        result = identity('A-00123', '10:31:02')
        self.assertEqual(reliable_value(result, 'receipt_number'), 'A-00123')
        self.assertEqual(reliable_value(result, 'transaction_time'), '10:31:02')
        self.assertEqual(result['receipt_number']['source_index'], 0)
        self.assertEqual(result['transaction_time']['source_index'], 1)
        self.assertEqual(result['receipt_number']['confidence'], .99)
        for label in ('TICKET', 'RECIBO', 'FACTURA', 'OPERACIÓN', 'TRANSACTION', 'N.º documento'):
            with self.subTest(label=label):
                self.assertEqual(reliable_value(encode(extract(observations([label + ': 0123']))), 'receipt_number'), '0123')
        self.assertEqual(reliable_value(encode(extract(observations(['TICKET N2026']))), 'receipt_number'), 'N2026')

    def test_not_random_tax_card_phone_amount_hours_or_invalid_time(self):
        result = encode(extract(observations(['NIF A12345678', 'CIF: 123456789', 'TEL 123456789',
            'VISA 1234567890123456', '1234567890123456', 'TOTAL 21.98', 'TICKET 21.98',
            'Horarios 10:30', '10:30', 'TIME 25:00', 'TIME 10:30:999', 'TICKETED 123', 'TICKET Ñ123', 'TICKET Á123'])))
        self.assertIsNone(result['receipt_number'])
        self.assertIsNone(result['transaction_time'])

    def test_missing_low_confidence_and_ambiguous_evidence(self):
        for confidence in (None, .94, float('nan'), True):
            result = identity('A-123', '10:30', confidence)
            self.assertIsNone(reliable_value(result, 'receipt_number'))
            self.assertIsNone(reliable_value(result, 'transaction_time'))
        result = encode(extract(observations(['TICKET 123', 'TICKET 456', 'TIME 10:00', 'TIME 11:00'])))
        self.assertEqual(result['receipt_number']['reason'], 'ambiguous_printed_values')
        self.assertIsNone(reliable_value(result, 'receipt_number'))
        self.assertIsNone(reliable_value(result, 'transaction_time'))

    def test_standalone_confidence_never_promoted_and_medium_difference_not_distinct(self):
        trusted = identity('123', '10:30')
        for score in (None, 0, .94, float('nan'), float('inf'), -1, 1.01):
            for number, time in (('123', '10:30'), ('456', '11:30')):
                with self.subTest(score=score, number=number):
                    candidate = identity(number, time, score)
                    for field in ('receipt_number', 'transaction_time'):
                        self.assertFalse(candidate[field]['reliable'])
                        self.assertEqual(candidate[field]['reason'], 'missing_or_low_native_confidence')
                        self.assertIsNone(reliable_value(candidate, field))
                    expected = ('exact', 'corroborated_same_transaction_time') if score == .94 and number == '123' else ('possible', 'insufficient_identity')
                    self.assertEqual(classify(candidate, trusted), expected)

    def test_reason_taxonomy_and_legacy_reliable_metadata(self):
        import copy
        strong = identity(time='21:41')
        self.assertEqual(strong['transaction_time']['reason'], 'reliable_native_confidence')
        legacy = copy.deepcopy(strong)
        legacy['transaction_time']['reason'] = 'literal_native_high_confidence'
        self.assertEqual(reliable_value(legacy, 'transaction_time'), '21:41')
        malformed = copy.deepcopy(strong)
        malformed['transaction_time']['reason'] = {}
        self.assertIsNone(reliable_value(malformed, 'transaction_time'))
        medium = identity(time='21:41', confidence=.88)
        self.assertFalse(medium['transaction_time']['reliable'])
        self.assertEqual(medium['transaction_time']['reason'], 'missing_or_low_native_confidence')
        self.assertEqual(classify(medium, legacy), ('exact', 'corroborated_same_transaction_time'))

    def test_policy_conflict_and_precision(self):
        self.assertEqual(classify(identity('123', '10:30'), identity('123', '11:30')), ('possible', 'conflicting_identifiers'))
        self.assertEqual(classify(identity('123', '10:30'), identity('456', '10:30')), ('possible', 'conflicting_identifiers'))
        self.assertEqual(classify(identity(time='10:30'), identity(time='10:30:22')), ('possible', 'time_precision_ambiguity'))
        self.assertEqual(classify(identity('123'), identity('456')), ('distinct', 'different_receipt_number'))


class IdentityConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.tmp)
        self.enterContext(patch.object(db, 'DB_PATH', str(self.root / 'test.db')))
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES(?,?,?,?)', (uid, str(uid), 'Test', 'unused'))
        self.receipt = ReceiptResult('Shop', 'home', 21.98, '2026-10-01')
        self.sequence = 0

    def pending(self, evidence=None, uid=1):
        self.sequence += 1
        filename = f'photo{self.sequence}.jpg'
        file = self.root / filename
        file.write_bytes(filename.encode())
        analysis = receipt_service.ReceiptAnalysis(self.receipt, None, (), ReceiptContext(),
            item_source={'lines': [], 'raw_ocr': ''}, receipt_identity=evidence)
        prepared = receipt_service.PreparedReceipt(str(file), filename, f'hash{self.sequence}', analysis, self.receipt)
        with patch('receipt_service.prepare_receipt', return_value=prepared):
            return prepare_api_receipt(uid, self.root, filename.encode(), '.jpg').pending_receipt_id

    def confirm(self, pending, override=False, uid=1):
        return confirm_api_pending_receipt(uid, pending, self.root, self.receipt, confirm_duplicate=override)

    def counts(self):
        with closing(db.get_connection()) as conn:
            names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                     if r[0] in ('expenses', 'expense_feedback') or r[0].startswith('assistant_')]
            return {name: conn.execute('SELECT COUNT(*) FROM "' + name + '"').fetchone()[0] for name in names}

    def test_hard_soft_distinct_persistence_and_override(self):
        cases = [
            (None, None, 'duplicate_candidate', 'insufficient_identity'),
            (identity('123'), identity('123'), 'exact_duplicate', 'same_receipt_number'),
            (identity('123'), identity('456'), 'ok', None),
            (identity(time='10:30'), identity(time='10:30'), 'exact_duplicate', 'same_transaction_time'),
            (identity(time='10:30'), identity(time='11:30'), 'ok', None),
            (identity('123'), None, 'duplicate_candidate', 'insufficient_identity'),
            (None, identity('123'), 'duplicate_candidate', 'insufficient_identity'),
            (identity('123'), identity('123', confidence=.5), 'duplicate_candidate', 'insufficient_identity'),
            (identity('123', '10:30'), identity('123', '11:30'), 'duplicate_candidate', 'conflicting_identifiers'),
        ]
        # Each subcase gets isolated merchant while keeping all existing rows.
        for i, (old, new, status, reason) in enumerate(cases):
            with self.subTest(i=i, status=status):
                self.receipt = ReceiptResult(f'Shop{i}', 'home', 21.98, '2026-10-01')
                first = self.pending(old)
                with patch('assistant_foundation.writer.save'):
                    self.assertEqual(self.confirm(first)['status'], 'ok')
                with closing(db.get_connection()) as conn:
                    row = conn.execute('SELECT * FROM expenses WHERE company=?', (self.receipt.merchant,)).fetchone()
                    self.assertEqual(row['receipt_number'], reliable_value(old, 'receipt_number'))
                    self.assertEqual(row['transaction_time'], reliable_value(old, 'transaction_time'))
                    self.assertEqual(json.loads(row['receipt_identity_json']) if row['receipt_identity_json'] else None, old)
                second = self.pending(new)
                before = self.counts()
                with patch('assistant_foundation.writer.save') as writer, patch('receipt_service.update_receipt_merchant_memory') as memory:
                    result = self.confirm(second)
                    self.assertEqual(result['status'], status)
                    if reason:
                        self.assertEqual(result['duplicate_reason'], reason)
                    if status != 'ok':
                        self.assertEqual(self.counts(), before)
                        writer.assert_not_called()
                        memory.assert_not_called()
                        self.assertEqual(db.get_api_pending_receipt(1, second)['state'], 'pending')
                        self.assertEqual(self.confirm(second, override=True)['status'], 'exact_duplicate' if status == 'exact_duplicate' else 'ok')
                        if status == 'exact_duplicate':
                            self.assertEqual(self.counts(), before)
                        else:
                            self.assertEqual(self.confirm(second, override=True)['status'], 'ok')
                            self.assertEqual(self.counts()['expenses'], before['expenses'] + 1)
                    else:
                        self.assertFalse(result['duplicate_purchase'])
                        self.assertEqual(self.counts()['expenses'], before['expenses'] + 1)
                        self.assertEqual(self.confirm(second)['status'], 'ok')
                        self.assertEqual(self.counts()['expenses'], before['expenses'] + 1)

    def test_cross_user_identical_identity_not_duplicate(self):
        self.assertEqual(self.confirm(self.pending(identity('123')))['status'], 'ok')
        self.assertEqual(self.confirm(self.pending(identity('123'), uid=2), uid=2)['status'], 'ok')

    def test_legacy_null_migration_is_idempotent(self):
        old_id = db.add_expense(1, '2026-10-01', 'Shop', 'home', 21.98, 'old.jpg')
        db.init_db()
        with closing(db.get_connection()) as conn:
            row = conn.execute('SELECT * FROM expenses WHERE id=?', (old_id,)).fetchone()
            self.assertIsNone(row['receipt_number'])
            self.assertIsNone(row['transaction_time'])
            self.assertIsNone(row['receipt_identity_json'])
        self.assertEqual(self.confirm(self.pending(identity('123')))['status'], 'duplicate_candidate')

    def test_atomic_different_photos_same_identity_only_one_save(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        first, second = self.pending(identity('123')), self.pending(identity('123'))
        barrier = Barrier(2)
        add = db.add_expense
        def together(*args, **kwargs):
            barrier.wait(timeout=5)
            return add(*args, **kwargs)
        with patch('db.add_expense', side_effect=together), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda pending: self.confirm(pending, override=True)['status'], [first, second]))
        self.assertEqual(sorted(results), ['exact_duplicate', 'ok'])
        self.assertEqual(self.counts()['expenses'], 1)
        self.assertEqual(self.counts()['expense_feedback'], 1)

    def test_old_schema_additive_migration_preserves_ids_and_ownership(self):
        eid = db.add_expense(1, '2026-10-01', 'Shop', 'home', 21.98, 'legacy.jpg')
        with closing(db.get_connection()) as conn, conn:
            before = tuple(conn.execute('SELECT id,user_id,date,company,amount,filename,created_at FROM expenses WHERE id=?', (eid,)).fetchone())
            for column in ('transaction_time', 'receipt_number', 'receipt_identity_json'):
                conn.execute('ALTER TABLE expenses DROP COLUMN ' + column)
        db.init_db()
        db.init_db()
        with closing(db.get_connection()) as conn:
            self.assertEqual(tuple(conn.execute('SELECT id,user_id,date,company,amount,filename,created_at FROM expenses WHERE id=?', (eid,)).fetchone()), before)
            row = conn.execute('SELECT transaction_time,receipt_number,receipt_identity_json FROM expenses WHERE id=?', (eid,)).fetchone()
            self.assertEqual(tuple(row), (None, None, None))
        self.assertEqual(self.confirm(self.pending(identity('123')))['status'], 'duplicate_candidate')

    def test_ambiguous_and_corrupt_persisted_identity_falls_back(self):
        self.assertEqual(self.confirm(self.pending(identity('123')))['status'], 'ok')
        ambiguous = encode(extract(observations(['TICKET 123', 'TICKET 456'])))
        self.assertEqual(self.confirm(self.pending(ambiguous))['status'], 'duplicate_candidate')
        with closing(db.get_connection()) as conn, conn:
            conn.execute("UPDATE expenses SET receipt_number='wrong-value'")
        self.assertEqual(self.confirm(self.pending(identity('123')))['status'], 'duplicate_candidate')

    def test_all_candidates_evaluated_exact_wins_over_legacy(self):
        db.add_expense(1, '2026-10-01', 'Shop', 'home', 21.98, 'legacy.jpg')
        first = self.pending(identity('123'))
        self.assertEqual(self.confirm(first, override=True)['status'], 'ok')
        different = self.pending(identity('456'))
        # Distinct from typed receipt, still possible relative to legacy receipt.
        self.assertEqual(self.confirm(different)['status'], 'duplicate_candidate')
        same = self.pending(identity('123'))
        self.assertEqual(self.confirm(same, override=True)['status'], 'exact_duplicate')
        self.assertEqual(self.counts()['expenses'], 2)

    def test_corroborated_time_physical_evidence_matrix_no_write_or_override(self):
        def projection(time, score, number=None):
            result = identity(number, time, score)
            if number:
                # Receipt number has independent native confidence >=0.95.
                result['receipt_number'] = identity(number)['receipt_number']
            return result
        cases = [
            ('A', projection('21:41', .8772786259651184), projection('21:41', .80859375),
             'exact_duplicate', 'corroborated_same_transaction_time'),
            ('B', projection('21:41', .877), projection('21:41', .79),
             'duplicate_candidate', 'insufficient_identity'),
            ('C', projection('21:41', .88), projection('21:42', .86),
             'duplicate_candidate', 'insufficient_identity'),
            ('D', projection('21:41', .96), projection('21:42', .97), 'ok', None),
            ('E', projection('21:41', .877, '123'), projection('21:41', .809, '456'),
             'duplicate_candidate', 'conflicting_identifiers'),
            ('F', projection('21:41', .877, '123'), projection('21:41', .809, '123'),
             'exact_duplicate', 'same_receipt_number'),
            ('boundary', projection('21:41', .80), projection('21:41', .80),
             'exact_duplicate', 'corroborated_same_transaction_time'),
            ('one-side', projection('21:41', .88), None, 'duplicate_candidate', 'insufficient_identity'),
        ]
        for name, old, new, status, reason in cases:
            with self.subTest(case=name):
                self.receipt = ReceiptResult('Charter' if name == 'A' else 'Charter-' + name,
                    'groceries', 9.56, '2026-10-06')
                first = self.pending(old)
                self.assertEqual(self.confirm(first)['status'], 'ok')
                with closing(db.get_connection()) as conn:
                    row = conn.execute('SELECT * FROM expenses WHERE company=?', (self.receipt.merchant,)).fetchone()
                    if old and old['transaction_time']['confidence'] < .95:
                        self.assertIsNone(row['transaction_time'])
                        self.assertFalse(json.loads(row['receipt_identity_json'])['transaction_time']['reliable'])
                        self.assertEqual(json.loads(row['receipt_identity_json'])['transaction_time']['reason'],
                                         'missing_or_low_native_confidence')
                second = self.pending(new)
                before = self.counts()
                with patch('assistant_foundation.writer.enabled', return_value=True), \
                     patch('assistant_foundation.writer.save') as writer, \
                     patch('receipt_service.update_receipt_merchant_memory') as memory:
                    result = self.confirm(second)
                    self.assertEqual(result['status'], status)
                    if reason:
                        self.assertEqual(result['duplicate_reason'], reason)
                    if status != 'ok':
                        self.assertEqual(self.counts(), before)
                        writer.assert_not_called()
                        memory.assert_not_called()
                        self.assertEqual(db.get_api_pending_receipt(1, second)['state'], 'pending')
                        if status == 'exact_duplicate':
                            for override in (True, False, True):
                                repeated = self.confirm(second, override=override)
                                self.assertEqual(repeated['status'], 'exact_duplicate')
                                self.assertEqual(repeated['duplicate_reason'], reason)
                                self.assertEqual(self.counts(), before)
                            writer.assert_not_called()
                            memory.assert_not_called()
                    else:
                        self.assertFalse(result['duplicate_purchase'])
                        self.assertEqual(self.counts()['expenses'], before['expenses'] + 1)
                        self.assertEqual(self.confirm(second), result)

    def test_corroborated_time_ambiguous_invalid_or_precision_mismatch_falls_back(self):
        old = identity(time='21:41', confidence=.877)
        self.assertEqual(self.confirm(self.pending(old))['status'], 'ok')
        import copy
        ambiguous = encode(extract(observations(['TIME 21:41', 'TIME 21:42'], .88)))
        invalid = copy.deepcopy(old)
        invalid['transaction_time']['value'] = '25:41'
        missing_index = copy.deepcopy(old)
        missing_index['transaction_time']['source_index'] = None
        for evidence in (ambiguous, invalid, missing_index, identity(time='21:41:00', confidence=.88)):
            with self.subTest(evidence=evidence['transaction_time']['reason']):
                self.assertEqual(self.confirm(self.pending(evidence))['status'], 'duplicate_candidate')
        self.assertEqual(self.counts()['expenses'], 1)

    def test_corroborated_time_concurrent_photos_override_cannot_double_save(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        first = self.pending(identity(time='21:41', confidence=.8772786259651184))
        second = self.pending(identity(time='21:41', confidence=.80859375))
        barrier = Barrier(2)
        add = db.add_expense
        def together(*args, **kwargs):
            barrier.wait(timeout=5)
            return add(*args, **kwargs)
        with patch('db.add_expense', side_effect=together), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda pid: self.confirm(pid, override=True)['status'], [first, second]))
        self.assertEqual(sorted(results), ['exact_duplicate', 'ok'])
        self.assertEqual(self.counts()['expenses'], 1)
        self.assertEqual(self.counts()['expense_feedback'], 1)

    def test_prepare_hint_is_advisory_confirm_closes_later_race(self):
        from api_receipt_lifecycle import get_api_pending_receipt
        first = self.pending(identity(time='21:41', confidence=.877))
        second = self.pending(identity(time='21:41', confidence=.809))
        self.assertIsNone(get_api_pending_receipt(1, second).duplicate_status)
        self.assertEqual(self.confirm(first)['status'], 'ok')
        refreshed = get_api_pending_receipt(1, second)
        self.assertEqual(refreshed.duplicate_status, 'exact_duplicate')
        self.assertEqual(refreshed.duplicate_reason, 'corroborated_same_transaction_time')
        self.assertEqual(self.confirm(second, override=True)['status'], 'exact_duplicate')
        self.assertEqual(self.counts()['expenses'], 1)

    def test_prepare_soft_distinct_and_cross_user_never_marked_exact(self):
        from api_receipt_lifecycle import get_api_pending_receipt
        self.assertEqual(self.confirm(self.pending(identity('123', '21:41')))['status'], 'ok')
        for evidence, uid in ((None, 1), (identity('456', '22:00'), 1), (identity('123', '21:41'), 2)):
            pid = self.pending(evidence, uid=uid)
            self.assertIsNone(get_api_pending_receipt(uid, pid).duplicate_status)
        self.assertEqual(self.counts()['expenses'], 1)
