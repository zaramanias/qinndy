import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

import db
import receipt_service
from receipt_models import ReceiptContext, ReceiptResult
from receipt_service import ReceiptAnalysis, PreparedReceipt
from api_receipt_lifecycle import prepare_api_receipt, get_api_pending_receipt


class ApiReceiptLifecycleTests(unittest.TestCase):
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
                             (uid, str(uid), 'Test', 'unused-hash'))
        self.file = self.root / 'receipt.jpg'
        self.file.write_bytes(b'image')
        self.prediction = ReceiptResult('CSA Modes', 'other', 12.5, None)
        self.analysis = ReceiptAnalysis(ReceiptResult('C&A', 'clothing', 12.5, None),
                                        'found', ('https://one.example',), ReceiptContext('es', 'ES'))
        self.prepared = PreparedReceipt(str(self.file), self.file.name, 'digest', self.analysis, self.prediction)

    def test_prepare_roundtrip_and_ownership(self):
        db.create_api_pending_receipt(1, 'existing', 'old.jpg', 'old.jpg', 'own-hash', '{}', '{}', '2099-01-01')
        db.create_api_pending_receipt(2, 'foreign', 'other.jpg', 'other.jpg', 'foreign-hash', '{}', '{}', '2099-01-01')
        before = datetime.now(timezone.utc)
        with patch('receipt_service.prepare_receipt', return_value=self.prepared) as prepare:
            result = prepare_api_receipt(1, self.root, b'image', '.jpg')
        after = datetime.now(timezone.utc)
        prepare.assert_called_once_with(1, self.root, b'image', '.jpg', pending_hashes=['own-hash'])
        row = db.get_api_pending_receipt(1, result.pending_receipt_id)
        self.assertGreaterEqual(len(result.pending_receipt_id), 43)
        self.assertEqual(json.loads(row['prediction_json']), {'merchant': 'CSA Modes', 'category': 'other', 'total': 12.5, 'date': None})
        self.assertEqual(set(json.loads(row['analysis_json'])), {'receipt', 'context', 'merchant_lookup_status', 'merchant_sources'})
        self.assertEqual(row['relative_path'], 'receipt.jpg')
        self.assertNotIn(str(self.root), str(row))
        self.assertEqual((self.root / row['relative_path']).resolve(), self.file)
        self.assertEqual(row['filename'], self.prepared.filename)
        self.assertEqual(row['file_hash'], self.prepared.file_hash)
        expiry = datetime.fromisoformat(row['expires_at'])
        self.assertGreaterEqual(expiry, before + timedelta(hours=24))
        self.assertLessEqual(expiry, after + timedelta(hours=24))
        self.assertEqual(datetime.fromisoformat(row['created_at']).utcoffset(), timedelta(0))
        with patch('receipt_service.prepare_receipt') as prepare, patch('receipt_service.analyze_receipt') as analyze:
            restored = get_api_pending_receipt(1, result.pending_receipt_id)
            self.assertEqual(restored, result)
            self.assertIsNone(get_api_pending_receipt(2, result.pending_receipt_id))
            self.assertIsNone(get_api_pending_receipt(1, 'missing'))
            prepare.assert_not_called()
            analyze.assert_not_called()

    def test_db_failure_cleans_file(self):
        with patch('receipt_service.prepare_receipt', return_value=self.prepared), \
             patch('db.create_api_pending_receipt', side_effect=sqlite3.IntegrityError('failure')), \
             patch('receipt_service.cancel_receipt', wraps=receipt_service.cancel_receipt) as cancel:
            with self.assertRaises(sqlite3.IntegrityError):
                prepare_api_receipt(1, self.root, b'image', '.jpg')
        cancel.assert_called_once_with(1, str(self.file), self.file.name)
        self.assertFalse(self.file.exists())
        self.assertEqual(db.get_user_api_pending_hashes(1), [])

    def test_duplicate_uses_existing_service(self):
        with patch('receipt_service.analyze_receipt', return_value=self.analysis) as analyze:
            first = prepare_api_receipt(1, self.root, b'new-image', '.jpg')
            with self.assertRaises(receipt_service.DuplicateReceiptFileError):
                prepare_api_receipt(1, self.root, b'new-image', '.jpg')
            analyze.assert_called_once()
        self.assertEqual(db.get_user_api_pending_hashes(1), [first.file_hash])

    def test_outside_root_rejected_and_cleaned(self):
        outside = self.folder / 'outside.jpg'
        outside.write_bytes(b'image')
        prepared = replace(self.prepared, path=str(self.root / '..' / 'outside.jpg'), filename=outside.name)
        with patch('receipt_service.prepare_receipt', return_value=prepared), \
             patch('receipt_service.cancel_receipt', wraps=receipt_service.cancel_receipt) as cancel:
            with self.assertRaises(ValueError):
                prepare_api_receipt(1, self.root, b'image', '.jpg')
        cancel.assert_called_once_with(1, prepared.path, prepared.filename)
        self.assertFalse(outside.exists())
        self.assertEqual(db.get_user_api_pending_hashes(1), [])

    def test_symlink_escape_rejected(self):
        outside = self.folder / 'outside.jpg'
        outside.write_bytes(b'image')
        link = self.root / 'link.jpg'
        link.symlink_to(outside)
        prepared = replace(self.prepared, path=str(link), filename=link.name)
        with patch('receipt_service.prepare_receipt', return_value=prepared):
            with self.assertRaises(ValueError):
                prepare_api_receipt(1, self.root, b'image', '.jpg')
        self.assertFalse(link.is_symlink())
        self.assertTrue(outside.exists())

    def prepare_confirmation(self):
        with patch('receipt_service.prepare_receipt', return_value=self.prepared):
            pending = prepare_api_receipt(1, self.root, b'image', '.jpg')
        return pending.pending_receipt_id

    def confirm(self, pending_id, receipt=None, uid=1):
        from api_receipt_lifecycle import confirm_api_pending_receipt
        return confirm_api_pending_receipt(uid, pending_id, self.root,
            receipt or ReceiptResult('C&A', 'clothing', 25.0, '2026-09-22'))

    def test_confirm_normal_and_replay(self):
        import merchant_memory
        from api_receipt_lifecycle import PendingReceiptConflictError
        pid = self.prepare_confirmation()
        with patch('receipt_service.confirm_receipt', wraps=receipt_service.confirm_receipt) as confirm:
            result = self.confirm(pid)
            self.assertEqual(result, {'status': 'ok', 'duplicate_purchase': False,
                'receipt': {'merchant': 'C&A', 'category': 'clothing', 'total': 25.0, 'date': '2026-09-22'}})
            confirm.assert_called_once_with(1, self.file.name, 'digest',
                ReceiptResult('C&A', 'clothing', 25.0, '2026-09-22'), self.prediction)
            self.file.unlink()  # Replay needs the journal, not the old image or TTL.
            with closing(db.get_connection()) as conn, conn:
                conn.execute('UPDATE api_pending_receipts SET expires_at=? WHERE id=?', ('2020-01-01', pid))
            self.assertEqual(self.confirm(pid), result)
            with self.assertRaises(PendingReceiptConflictError):
                self.confirm(pid, ReceiptResult('Different', 'clothing', 25, '2026-09-22'))
            self.assertEqual(confirm.call_count, 1)
        expense = db.get_expense_by_file_hash(1, 'digest')
        self.assertEqual(expense['feedback']['predicted_merchant'], 'CSA Modes')
        self.assertEqual(expense['feedback']['predicted_category'], 'other')
        self.assertEqual(expense['feedback']['final_total'], 25)
        self.assertIsNone(db.get_expense_by_file_hash(2, 'digest'))
        self.assertEqual(len(db.get_user_expenses(1)), 1)
        row = db.get_api_pending_receipt(1, pid)
        self.assertEqual(row['state'], 'confirmed')
        self.assertEqual(json.loads(row['result_json']), result)
        self.assertEqual(merchant_memory.lookup_rule(1, 'CSA Modes', path=self.folder / 'merchant_memory.db')['merchant'], 'C&A')

    def test_duplicate_warning_preserved(self):
        pid = self.prepare_confirmation()
        db.add_expense(1, '2026-09-22', 'C&A', 'clothing', 25, 'other.jpg')
        result = self.confirm(pid)
        self.assertTrue(result['duplicate_purchase'])
        self.assertEqual(result['status'], 'duplicate_candidate')
        self.assertEqual(db.get_api_pending_receipt(1, pid)['state'], 'pending')
        self.assertIsNone(db.get_api_pending_receipt(1, pid)['result_json'])
        self.assertEqual(len(db.get_user_expenses(1)), 1)
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM expense_feedback').fetchone()[0], 0)
        from api_receipt_lifecycle import confirm_api_pending_receipt
        final = ReceiptResult('C&A', 'clothing', 25, '2026-09-22')
        with patch('assistant_foundation.writer.save') as writer:
            self.assertEqual(self.confirm(pid)['status'], 'duplicate_candidate')
            writer.assert_not_called()
        saved = confirm_api_pending_receipt(1, pid, self.root, final, confirm_duplicate=True)
        self.assertEqual(saved['status'], 'ok')
        self.assertEqual(confirm_api_pending_receipt(1, pid, self.root, final, confirm_duplicate=True), saved)
        self.assertEqual(self.confirm(pid), saved)
        self.assertEqual(len(db.get_user_expenses(1)), 2)

    def test_confirmation_unavailable_and_invalid_fields(self):
        from api_receipt_lifecycle import PendingReceiptUnavailableError
        pid = self.prepare_confirmation()
        with patch('receipt_service.confirm_receipt') as confirm:
            for uid, key in ((2, pid), (1, 'unknown')):
                with self.assertRaises(PendingReceiptUnavailableError):
                    self.confirm(key, uid=uid)
            for change in ({'merchant': '  '}, {'category': 'unknown'}, {'total': 0},
                           {'total': -1}, {'total': float('nan')}, {'date': None}, {'date': '2026-02-31'}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    self.confirm(pid, replace(ReceiptResult('C&A', 'clothing', 25, '2026-09-22'), **change))
            confirm.assert_not_called()
        self.assertEqual(db.get_api_pending_receipt(1, pid)['state'], 'pending')

    def test_expired_missing_and_escaped_file_rejected(self):
        from api_receipt_lifecycle import PendingReceiptUnavailableError
        pid = self.prepare_confirmation()
        outside = self.folder / 'outside.jpg'
        outside.write_bytes(b'image')
        (self.root / 'escape.jpg').symlink_to(outside)
        with patch('receipt_service.confirm_receipt') as confirm:
            for expiry, path in [('2020-01-01', 'receipt.jpg'), ('2099-01-01', 'missing.jpg'),
                                 ('2099-01-01', '../outside.jpg'), ('2099-01-01', 'escape.jpg')]:
                with closing(db.get_connection()) as conn, conn:
                    conn.execute('UPDATE api_pending_receipts SET expires_at=?, relative_path=? WHERE id=?',
                                 (expiry, path, pid))
                with self.assertRaises(PendingReceiptUnavailableError):
                    self.confirm(pid)
            confirm.assert_not_called()
        self.assertTrue(outside.exists())

    def test_failure_before_save_resets(self):
        pid = self.prepare_confirmation()
        error = RuntimeError('before save')
        with patch('receipt_service.confirm_receipt', side_effect=error):
            with self.assertRaises(RuntimeError) as caught:
                self.confirm(pid)
        self.assertIs(caught.exception, error)
        row = db.get_api_pending_receipt(1, pid)
        self.assertEqual(row['state'], 'pending')
        self.assertIsNone(row['result_json'])
        self.assertEqual(len(db.get_user_expenses(1)), 0)

    def test_partial_save_recovers_memory_without_second_expense(self):
        import merchant_memory
        pid = self.prepare_confirmation()
        helper = receipt_service.update_receipt_merchant_memory
        calls = []
        def fail_once(*args):
            calls.append(args)
            if len(calls) == 1:
                raise RuntimeError('memory unavailable')
            return helper(*args)
        with patch('receipt_service.update_receipt_merchant_memory', side_effect=fail_once), \
             patch('db.add_expense', wraps=db.add_expense) as add:
            result = self.confirm(pid)
            add.assert_called_once()
        self.assertEqual(result['status'], 'ok')
        self.assertFalse(result['duplicate_purchase'])
        self.assertEqual(len(calls), 2)
        self.assertEqual(db.get_api_pending_receipt(1, pid)['state'], 'confirmed')
        self.assertEqual(merchant_memory.lookup_rule(1, 'CSA Modes', path=self.folder / 'merchant_memory.db')['category'], 'clothing')

    def test_mismatched_existing_expense_not_recovered(self):
        pid = self.prepare_confirmation()
        db.add_expense(1, '2026-09-22', 'Different', 'other', 99, self.file.name, file_hash='digest')
        with patch('receipt_service.update_receipt_merchant_memory') as memory:
            result = self.confirm(pid)
            self.assertEqual(result['status'], 'exact_duplicate')
            self.assertEqual(result['duplicate_reason'], 'same_file')
            memory.assert_not_called()
        self.assertEqual(db.get_api_pending_receipt(1, pid)['state'], 'pending')
        self.assertEqual(db.get_expense_by_file_hash(1, 'digest')['company'], 'Different')

    def test_memory_recovery_failure_keeps_journal(self):
        from api_receipt_lifecycle import PendingReceiptBusyError
        pid = self.prepare_confirmation()
        with patch('receipt_service.update_receipt_merchant_memory', side_effect=RuntimeError('memory')):
            with self.assertRaises(RuntimeError):
                self.confirm(pid)
        row = db.get_api_pending_receipt(1, pid)
        self.assertEqual(row['state'], 'confirming')
        self.assertEqual(json.loads(row['result_json'])['receipt']['total'], 25)
        self.assertEqual(self.confirm(pid)['status'], 'ok')
        self.assertEqual(len(db.get_user_expenses(1)), 1)

    def test_complete_failure_keeps_confirming(self):
        from api_receipt_lifecycle import ReceiptConfirmationJournalError, PendingReceiptBusyError
        pid = self.prepare_confirmation()
        with patch('db.complete_api_pending_confirmation', return_value=False):
            with self.assertRaises(ReceiptConfirmationJournalError):
                self.confirm(pid)
        self.assertEqual(db.get_api_pending_receipt(1, pid)['state'], 'confirming')
        with patch('receipt_service.confirm_receipt') as confirm:
            self.assertEqual(self.confirm(pid)['status'], 'ok')
            confirm.assert_not_called()
        self.assertEqual(len(db.get_user_expenses(1)), 1)

    def test_concurrent_confirmation_calls_service_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from api_receipt_lifecycle import PendingReceiptBusyError
        pid = self.prepare_confirmation()
        barrier = Barrier(2)
        claim = db.claim_api_pending_confirmation
        def synchronized_claim(*args):
            barrier.wait(timeout=5)
            return claim(*args)
        def run():
            try:
                return self.confirm(pid)['status']
            except PendingReceiptBusyError:
                return 'busy'
        with patch('db.claim_api_pending_confirmation', side_effect=synchronized_claim), \
             patch('receipt_service.confirm_receipt', wraps=receipt_service.confirm_receipt) as confirm, \
             ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _: run(), range(2))), ['busy', 'ok'])
            confirm.assert_called_once()
        self.assertEqual(len(db.get_user_expenses(1)), 1)

    def test_journal_is_persisted_before_service_call(self):
        pid = self.prepare_confirmation()
        service = receipt_service.confirm_receipt
        def inspect_then_confirm(*args):
            row = db.get_api_pending_receipt(1, pid)
            self.assertEqual(row['state'], 'confirming')
            journal = json.loads(row['result_json'])
            self.assertEqual(journal['receipt'], {'merchant': 'C&A', 'category': 'clothing',
                                                 'total': 25.0, 'date': '2026-09-22'})
            self.assertFalse(journal['duplicate_purchase'])
            self.assertIsNone(db.get_expense_by_file_hash(1, 'digest'))
            return service(*args)
        with patch('receipt_service.confirm_receipt', side_effect=inspect_then_confirm):
            self.confirm(pid, ReceiptResult(' C&A ', 'Одежда', 25, '2026-09-22'))

    def test_matching_expense_without_feedback_is_not_recovered(self):
        pid = self.prepare_confirmation()
        db.add_expense(1, '2026-09-22', 'C&A', 'clothing', 25, self.file.name, file_hash='digest')
        with patch('receipt_service.update_receipt_merchant_memory') as memory:
            result = self.confirm(pid)
            self.assertEqual(result['status'], 'exact_duplicate')
            self.assertEqual(result['duplicate_reason'], 'same_file')
            memory.assert_not_called()
        self.assertEqual(db.get_api_pending_receipt(1, pid)['state'], 'pending')

    def confirming_fixture(self, *, legacy=False, stale=False):
        pid = self.prepare_confirmation()
        journal = {'receipt': {'merchant': 'C&A', 'category': 'clothing', 'total': 25.0, 'date': '2026-09-22'},
                   'duplicate_purchase': False}
        if not legacy:
            journal.update(version=1, claim_id='old', claimed_at=(datetime.now(timezone.utc) - timedelta(seconds=121 if stale else 0)).isoformat())
        raw = json.dumps(journal)
        db.claim_api_pending_confirmation(1, pid, raw)
        return pid, raw

    def test_fresh_busy_different_conflict_and_ownership(self):
        from api_receipt_lifecycle import PendingReceiptBusyError, PendingReceiptConflictError, PendingReceiptUnavailableError
        pid, raw = self.confirming_fixture()
        with patch('receipt_service.confirm_receipt') as confirm:
            with self.assertRaises(PendingReceiptBusyError):
                self.confirm(pid)
            with self.assertRaises(PendingReceiptConflictError):
                self.confirm(pid, ReceiptResult('Different', 'clothing', 25, '2026-09-22'))
            with self.assertRaises(PendingReceiptUnavailableError):
                self.confirm(pid, uid=2)
            confirm.assert_not_called()
        self.assertEqual(db.get_api_pending_receipt(1, pid)['result_json'], raw)

    def test_stale_and_legacy_reclaim(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                pid, raw = self.confirming_fixture(legacy=legacy, stale=True)
                with patch('receipt_service.confirm_receipt', wraps=receipt_service.confirm_receipt) as confirm:
                    result = self.confirm(pid)
                    confirm.assert_called_once()
                    self.assertEqual(self.confirm(pid), result)
                self.assertEqual(set(result), {'status', 'receipt', 'duplicate_purchase'})
                # Isolate the next scenario, keeping production cleanup unchanged.
                with closing(db.get_connection()) as conn, conn:
                    conn.execute('DELETE FROM expenses')
                    conn.execute('DELETE FROM api_pending_receipts')

    def test_fresh_and_legacy_saved_expense_recovery(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                pid, raw = self.confirming_fixture(legacy=legacy)
                receipt_service.confirm_receipt(1, self.file.name, 'digest',
                    ReceiptResult('C&A', 'clothing', 25, '2026-09-22'), self.prediction)
                with patch('receipt_service.confirm_receipt', side_effect=AssertionError('No second expense')):
                    self.assertEqual(self.confirm(pid)['status'], 'ok')
                self.assertEqual(len(db.get_user_expenses(1)), 1)
                with closing(db.get_connection()) as conn, conn:
                    conn.execute('DELETE FROM expenses')
                    conn.execute('DELETE FROM api_pending_receipts')

    def test_concurrent_stale_retries_one_winner(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from api_receipt_lifecycle import PendingReceiptBusyError
        pid, raw = self.confirming_fixture(stale=True)
        barrier = Barrier(2)
        replace_claim = db.replace_api_pending_confirmation_claim
        def racing(*args):
            barrier.wait(timeout=5)
            return replace_claim(*args)
        def run():
            try:
                return self.confirm(pid)['status']
            except PendingReceiptBusyError:
                return 'busy'
        with patch('db.replace_api_pending_confirmation_claim', side_effect=racing), \
             patch('receipt_service.confirm_receipt', wraps=receipt_service.confirm_receipt) as confirm, \
             ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _: run(), range(2))), ['busy', 'ok'])
            confirm.assert_called_once()

    def test_old_worker_saves_after_reclaim(self):
        pid, raw = self.confirming_fixture(stale=True)
        replace_claim = db.replace_api_pending_confirmation_claim
        service_confirm = receipt_service.confirm_receipt
        def old_worker_finishes(*args):
            won = replace_claim(*args)
            service_confirm(1, self.file.name, 'digest',
                ReceiptResult('C&A', 'clothing', 25, '2026-09-22'), self.prediction)
            self.assertFalse(db.complete_api_pending_confirmation(1, pid, raw, '{}'))
            self.assertFalse(db.reset_api_pending_confirmation(1, pid, raw))
            return won
        with patch('db.replace_api_pending_confirmation_claim', side_effect=old_worker_finishes), \
             patch('receipt_service.confirm_receipt', side_effect=AssertionError('No second write')):
            self.assertEqual(self.confirm(pid)['status'], 'ok')
        self.assertEqual(len(db.get_user_expenses(1)), 1)

    def test_duplicate_warning_no_writer_or_memory_and_cancel(self):
        from api_receipt_lifecycle import cancel_api_pending_receipt
        pid = self.prepare_confirmation()
        db.add_expense(1, '2026-09-22', 'C&A', 'clothing', 25, 'old.jpg')
        with closing(db.get_connection()) as conn, conn:
            raw = json.loads(db.get_api_pending_receipt(1, pid)['analysis_json'])
            raw['item_source'] = {'raw_ocr': 'TIME? 10:00 / 11:00 TICKET?'}
            conn.execute('UPDATE api_pending_receipts SET analysis_json=? WHERE id=?', (json.dumps(raw), pid))
        def counts():
            with closing(db.get_connection()) as conn:
                tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                          if r[0] in ('expenses', 'expense_feedback') or r[0].startswith('assistant_')]
                return {table: conn.execute('SELECT COUNT(*) FROM "' + table + '"').fetchone()[0]
                        for table in tables}
        before = counts()
        with patch('assistant_foundation.writer.enabled', return_value=True), \
             patch('assistant_foundation.writer.save') as writer, \
             patch('receipt_service.update_receipt_merchant_memory') as memory:
            self.assertEqual(self.confirm(pid)['status'], 'duplicate_candidate')
            self.assertEqual(self.confirm(pid)['status'], 'duplicate_candidate')
            self.assertEqual(counts(), before)
            writer.assert_not_called()
            memory.assert_not_called()
        cancel_api_pending_receipt(1, pid, self.root)
        self.assertEqual(counts(), before)
        self.assertIsNone(db.get_api_pending_receipt(1, pid))

    def test_explicit_override_writer_once_and_replay(self):
        from api_receipt_lifecycle import confirm_api_pending_receipt
        pid = self.prepare_confirmation()
        db.add_expense(1, '2026-09-22', 'C&A', 'clothing', 25, 'old.jpg')
        with closing(db.get_connection()) as conn, conn:
            raw = json.loads(db.get_api_pending_receipt(1, pid)['analysis_json'])
            raw['item_source'] = {'raw_ocr': 'literal source'}
            conn.execute('UPDATE api_pending_receipts SET analysis_json=? WHERE id=?', (json.dumps(raw), pid))
        final = ReceiptResult('C&A', 'clothing', 25, '2026-09-22')
        with patch('assistant_foundation.writer.enabled', return_value=True), \
             patch('assistant_foundation.writer.save') as writer:
            self.assertEqual(self.confirm(pid)['status'], 'duplicate_candidate')
            writer.assert_not_called()
            result = confirm_api_pending_receipt(1, pid, self.root, final, confirm_duplicate=True)
            self.assertEqual(result['status'], 'ok')
            self.assertTrue(result['duplicate_purchase'])
            self.assertEqual(confirm_api_pending_receipt(1, pid, self.root, final, confirm_duplicate=True), result)
            writer.assert_called_once()
            self.assertEqual(writer.call_args.args[3], raw['item_source'])
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM expenses').fetchone()[0], 2)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM expense_feedback').fetchone()[0], 1)

    def test_two_different_pending_race_warns_before_second_write(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from dataclasses import asdict
        from api_receipt_lifecycle import confirm_api_pending_receipt
        first = self.prepare_confirmation()
        second_file = self.root / 'second.jpg'
        second_file.write_bytes(b'new photo')
        row = db.get_api_pending_receipt(1, first)
        db.create_api_pending_receipt(1, 'second-pending', second_file.name, second_file.name,
                                      'second-hash', row['prediction_json'], row['analysis_json'], row['expires_at'])
        barrier = Barrier(2)
        add = db.add_expense
        def simultaneous_save(*args, **kwargs):
            barrier.wait(timeout=5)
            return add(*args, **kwargs)
        with patch('db.add_expense', side_effect=simultaneous_save), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda pid: self.confirm(pid)['status'], [first, 'second-pending']))
        self.assertEqual(sorted(results), ['duplicate_candidate', 'ok'])
        self.assertEqual(len(db.get_user_expenses(1)), 1)
        warning_id = [first, 'second-pending'][results.index('duplicate_candidate')]
        self.assertEqual(db.get_api_pending_receipt(1, warning_id)['state'], 'pending')

    def test_raw_time_number_not_typed_evidence_falls_back(self):
        # No authoritative time/number fields exist in ReceiptResult/source
        # lifecycle today: raw OCR alone must not bypass candidate warning.
        pid = self.prepare_confirmation()
        db.add_expense(1, '2026-09-22', 'C&A', 'clothing', 25, 'old.jpg')
        for raw_text in ('', 'TIME 10:00 TICKET 123', 'TIME? 10:00 or 11:00 TICKET?'):
            with self.subTest(raw=bool(raw_text)):
                with closing(db.get_connection()) as conn, conn:
                    raw = json.loads(db.get_api_pending_receipt(1, pid)['analysis_json'])
                    raw['item_source'] = {'raw_ocr': raw_text}
                    conn.execute('UPDATE api_pending_receipts SET analysis_json=? WHERE id=?', (json.dumps(raw), pid))
                self.assertEqual(self.confirm(pid)['status'], 'duplicate_candidate')
        self.assertEqual(len(db.get_user_expenses(1)), 1)

    def test_concurrent_explicit_overrides_one_save(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from api_receipt_lifecycle import PendingReceiptBusyError, confirm_api_pending_receipt
        pid = self.prepare_confirmation()
        db.add_expense(1, '2026-09-22', 'C&A', 'clothing', 25, 'old.jpg')
        self.assertEqual(self.confirm(pid)['status'], 'duplicate_candidate')
        barrier = Barrier(2)
        claim = db.claim_api_pending_confirmation
        def synchronized_claim(*args):
            barrier.wait(timeout=5)
            return claim(*args)
        def run(_):
            try:
                return confirm_api_pending_receipt(1, pid, self.root,
                    ReceiptResult('C&A', 'clothing', 25, '2026-09-22'), confirm_duplicate=True)['status']
            except PendingReceiptBusyError:
                return 'busy'
        with patch('db.claim_api_pending_confirmation', side_effect=synchronized_claim), \
             ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(run, range(2))), ['busy', 'ok'])
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM expenses').fetchone()[0], 2)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM expense_feedback').fetchone()[0], 1)
