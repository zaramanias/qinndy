import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import db


class ApiPendingReceiptTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (?,?,?,?)',
                             (uid, str(uid), 'Test', 'unused-hash'))
        self.prediction = '{ "merchant": "Магазин", "custom": null }'
        self.analysis = '{\n "unknown_structure": [1, 2]\n}'

    def create(self, uid=1, pending_id='pending-a', digest='hash-a'):
        db.create_api_pending_receipt(uid, pending_id, 'receipt.jpg', str(uid) + '/receipt.jpg',
                                      digest, self.prediction, self.analysis, '2099-01-01T00:00:00+00:00')

    def test_create_get_json_and_persistence(self):
        self.create()
        db.init_db()
        row = db.get_api_pending_receipt(1, 'pending-a')
        self.assertEqual(row['id'], 'pending-a')
        self.assertEqual(row['user_id'], 1)
        self.assertEqual(row['filename'], 'receipt.jpg')
        self.assertEqual(row['relative_path'], '1/receipt.jpg')
        self.assertEqual(row['file_hash'], 'hash-a')
        self.assertEqual(row['prediction_json'], self.prediction)
        self.assertEqual(row['analysis_json'], self.analysis)
        self.assertEqual(row['state'], 'pending')
        self.assertIsNone(row['result_json'])
        self.assertTrue(row['created_at'])
        self.assertEqual(row['expires_at'], '2099-01-01T00:00:00+00:00')

    def test_get_ownership(self):
        self.create()
        self.assertIsNone(db.get_api_pending_receipt(2, 'pending-a'))
        self.assertIsNone(db.get_api_pending_receipt(1, 'missing'))

    def test_unique_hash_per_user(self):
        self.create()
        with self.assertRaises(db.PendingReceiptDuplicateError):
            self.create(pending_id='another')
        self.create(uid=2, pending_id='other-user')
        self.assertEqual(db.get_api_pending_receipt(2, 'other-user')['file_hash'], 'hash-a')

    def test_active_hashes_are_user_scoped(self):
        self.create()
        self.create(pending_id='second', digest='hash-b')
        self.create(uid=2, pending_id='other', digest='private-hash')
        self.assertEqual(set(db.get_user_api_pending_hashes(1)), {'hash-a', 'hash-b'})
        self.assertEqual(db.get_user_api_pending_hashes(2), ['private-hash'])
        self.assertEqual(db.get_user_api_pending_hashes(999), [])

    def test_delete_owner_only(self):
        self.create()
        db.delete_api_pending_receipt(2, 'pending-a')
        self.assertIsNotNone(db.get_api_pending_receipt(1, 'pending-a'))
        db.delete_api_pending_receipt(1, 'pending-a')
        self.assertIsNone(db.get_api_pending_receipt(1, 'pending-a'))

    def test_transition_compare_and_set(self):
        self.create()
        self.assertFalse(db.transition_api_pending_receipt(2, 'pending-a', 'pending', 'confirming'))
        self.assertTrue(db.transition_api_pending_receipt(1, 'pending-a', 'pending', 'confirming'))
        self.assertFalse(db.transition_api_pending_receipt(1, 'pending-a', 'pending', 'confirming'))
        self.assertEqual(db.get_api_pending_receipt(1, 'pending-a')['state'], 'confirming')
        self.assertTrue(db.transition_api_pending_receipt(1, 'pending-a', 'confirming', 'confirmed'))
        self.assertFalse(db.transition_api_pending_receipt(1, 'missing', 'pending', 'cancelling'))

    def test_concurrent_transition_one_winner(self):
        self.create()
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda state: db.transition_api_pending_receipt(
                1, 'pending-a', 'pending', state), ['confirming', 'cancelling']))
        self.assertEqual(sorted(results), [False, True])

    def test_foreign_key_cascade(self):
        self.create()
        with closing(db.get_connection()) as conn, conn:
            conn.execute('DELETE FROM users WHERE id=1')
            self.assertEqual(conn.execute('SELECT count(*) FROM api_pending_receipts').fetchone()[0], 0)

    def test_invalid_state_rejected(self):
        self.create()
        with self.assertRaises(sqlite3.IntegrityError):
            db.transition_api_pending_receipt(1, 'pending-a', 'pending', 'invalid')
        self.assertEqual(db.get_api_pending_receipt(1, 'pending-a')['state'], 'pending')

    def test_claim_preserves_opaque_json_and_second_claim_fails(self):
        self.create()
        journal = '{\n "final": "Исправлено", "extra": [null, 1] }'
        self.assertTrue(db.claim_api_pending_confirmation(1, 'pending-a', journal))
        self.assertFalse(db.claim_api_pending_confirmation(1, 'pending-a', '{"different": true}'))
        db.init_db()
        row = db.get_api_pending_receipt(1, 'pending-a')
        self.assertEqual(row['state'], 'confirming')
        self.assertEqual(row['result_json'], journal)
        self.assertEqual(row['prediction_json'], self.prediction)
        self.assertEqual(row['analysis_json'], self.analysis)

    def test_complete_replaces_journal(self):
        self.create()
        self.assertTrue(db.claim_api_pending_confirmation(1, 'pending-a', '{"final": 1}'))
        result = '{ "expense_id": 42, "duplicate": false }'
        self.assertTrue(db.complete_api_pending_confirmation(1, 'pending-a', '{"final": 1}', result))
        row = db.get_api_pending_receipt(1, 'pending-a')
        self.assertEqual(row['state'], 'confirmed')
        self.assertEqual(row['result_json'], result)
        self.assertFalse(db.complete_api_pending_confirmation(1, 'pending-a', '{"keep": true}', '{}'))
        self.assertEqual(db.get_api_pending_receipt(1, 'pending-a')['result_json'], result)

    def test_reset_clears_journal(self):
        self.create()
        self.assertTrue(db.claim_api_pending_confirmation(1, 'pending-a', '{"final": 1}'))
        self.assertTrue(db.reset_api_pending_confirmation(1, 'pending-a', '{"final": 1}'))
        row = db.get_api_pending_receipt(1, 'pending-a')
        self.assertEqual(row['state'], 'pending')
        self.assertIsNone(row['result_json'])
        self.assertFalse(db.reset_api_pending_confirmation(1, 'pending-a', '{"final": 1}'))

    def test_journal_operations_reject_wrong_states(self):
        self.create()
        operations = [
            (lambda: db.claim_api_pending_confirmation(1, 'pending-a', '{}'),
             ('confirming', 'cancelling', 'confirmed')),
            (lambda: db.complete_api_pending_confirmation(1, 'pending-a', '{"keep": true}', '{}'),
             ('pending', 'cancelling', 'confirmed')),
            (lambda: db.reset_api_pending_confirmation(1, 'pending-a', '{"keep": true}'),
             ('pending', 'cancelling', 'confirmed')),
        ]
        for operation, states in operations:
            for state in states:
                with self.subTest(operation=operation, state=state):
                    with closing(db.get_connection()) as conn, conn:
                        conn.execute('UPDATE api_pending_receipts SET state=?, result_json=? WHERE id=?',
                                     (state, '{"keep": true}', 'pending-a'))
                    before = db.get_api_pending_receipt(1, 'pending-a')
                    self.assertFalse(operation())
                    self.assertEqual(db.get_api_pending_receipt(1, 'pending-a'), before)

    def test_journal_ownership_and_unknown_id(self):
        self.create()
        operations = [
            ('pending', lambda uid, pid: db.claim_api_pending_confirmation(uid, pid, '{}')),
            ('confirming', lambda uid, pid: db.complete_api_pending_confirmation(uid, pid, '{"keep": true}', '{}')),
            ('confirming', lambda uid, pid: db.reset_api_pending_confirmation(uid, pid, '{"keep": true}')),
        ]
        for state, operation in operations:
            with closing(db.get_connection()) as conn, conn:
                conn.execute('UPDATE api_pending_receipts SET state=?, result_json=? WHERE id=?',
                             (state, '{"keep": true}', 'pending-a'))
            before = db.get_api_pending_receipt(1, 'pending-a')
            self.assertFalse(operation(2, 'pending-a'))
            self.assertFalse(operation(1, 'missing'))
            self.assertEqual(db.get_api_pending_receipt(1, 'pending-a'), before)

    def test_concurrent_claim_keeps_winning_journal(self):
        from threading import Barrier
        self.create()
        barrier = Barrier(2)
        def claim(journal):
            barrier.wait(timeout=5)
            return db.claim_api_pending_confirmation(1, 'pending-a', journal)
        journals = ['{"final": 1}', '{"final": 2}']
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(claim, journals))
        self.assertEqual(sorted(results), [False, True])
        row = db.get_api_pending_receipt(1, 'pending-a')
        self.assertEqual(row['state'], 'confirming')
        self.assertEqual(row['result_json'], journals[results.index(True)])

    def test_claim_replacement_fences_old_worker(self):
        self.create()
        self.assertTrue(db.claim_api_pending_confirmation(1, 'pending-a', 'old'))
        self.assertFalse(db.replace_api_pending_confirmation_claim(2, 'pending-a', 'old', 'new'))
        self.assertTrue(db.replace_api_pending_confirmation_claim(1, 'pending-a', 'old', 'new'))
        self.assertFalse(db.replace_api_pending_confirmation_claim(1, 'pending-a', 'old', 'other'))
        self.assertFalse(db.complete_api_pending_confirmation(1, 'pending-a', 'old', 'done'))
        self.assertFalse(db.reset_api_pending_confirmation(1, 'pending-a', 'old'))
        self.assertEqual(db.get_api_pending_receipt(1, 'pending-a')['result_json'], 'new')
        self.assertTrue(db.complete_api_pending_confirmation(1, 'pending-a', 'new', 'done'))
