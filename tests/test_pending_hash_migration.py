import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import db
import api_receipt_lifecycle as lifecycle
import receipt_service
from api_expense_service import delete_api_expense
from receipt_models import ReceiptResult, ReceiptContext


class PendingHashMigrationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        patcher = patch.object(db, 'DB_PATH', str(self.root / 'db.sqlite'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (?,?,?,?)',
                             (uid, str(uid), 'Test', 'unused'))

    def create(self, pid, digest='same', uid=1):
        db.create_api_pending_receipt(uid, pid, 'receipt.jpg', 'receipt.jpg', digest, '{}', '{}', '2099-01-01')

    def test_migration_preserves_rows_and_constraints(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute('DROP TABLE api_pending_receipts')
            conn.execute(db._PENDING_SCHEMA.format(table='api_pending_receipts').replace(
                'ON DELETE CASCADE', 'ON DELETE CASCADE, UNIQUE(user_id,file_hash)'))
            for i, state in enumerate(('pending', 'confirming', 'cancelling', 'confirmed')):
                conn.execute('INSERT INTO api_pending_receipts VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                    (str(i), 1, 'file', 'relative', str(i), '{ "prediction": 1 }', '{}', state,
                     '2020-01-01', '2099-01-01', '{ "journal": "unaltered" }'))
            before = [tuple(r) for r in conn.execute('SELECT * FROM api_pending_receipts ORDER BY id')]
        db.init_db()
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            self.assertEqual([tuple(r) for r in conn.execute('SELECT * FROM api_pending_receipts ORDER BY id')], before)
            indexes = conn.execute('PRAGMA index_list(api_pending_receipts)').fetchall()
            self.assertEqual(next(r['unique'] for r in indexes if r['name'] == 'api_pending_user_hash'), 0)
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE api_pending_receipts SET state='invalid'")
            conn.execute('DELETE FROM users WHERE id=1')
            self.assertEqual(conn.execute('SELECT count(*) FROM api_pending_receipts').fetchone()[0], 0)

    def test_active_hashes_and_reuse(self):
        for state in ('pending', 'confirming', 'cancelling', 'confirmed'):
            for expired in (False, True):
                pid = state + str(expired)
                self.create(pid, digest=pid)
                with closing(db.get_connection()) as conn, conn:
                    conn.execute('UPDATE api_pending_receipts SET state=?,expires_at=? WHERE id=?',
                                 (state, '2020-01-01' if expired else '2099-01-01', pid))
                if expired or state == 'confirmed':
                    self.create('new-' + pid, digest=pid, uid=2)
                    self.create('reuse-' + pid, digest=pid)
                else:
                    with self.assertRaises(db.PendingReceiptDuplicateError):
                        self.create('blocked-' + pid, digest=pid)
        hashes = db.get_user_api_pending_hashes(1)
        self.assertEqual(len(hashes), 8)  # Three originals and five replacements.
        self.assertEqual(len(db.list_user_api_pending_receipts(1)), 13)
        self.assertEqual(len(db.get_user_api_pending_hashes(2)), 5)
        self.assertEqual(db.get_user_api_pending_hashes(999), [])

    def test_concurrent_create_one_winner(self):
        barrier = Barrier(2)
        def run(pid):
            barrier.wait(timeout=5)
            try:
                self.create(pid)
                return True
            except db.PendingReceiptDuplicateError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(run, ('one', 'two'))), [False, True])

    def test_prepare_race_cleans_loser(self):
        barrier = Barrier(2)
        receipt = ReceiptResult('Shop', 'groceries', 12, '2026-09-23')
        analysis = receipt_service.ReceiptAnalysis(receipt, None, (), ReceiptContext())
        def prepare(uid, root, content, extension, pending_hashes):
            path = root / (content.decode() + '.jpg')
            path.write_bytes(b'image')
            barrier.wait(timeout=5)
            return receipt_service.PreparedReceipt(str(path), path.name, 'same', analysis, receipt)
        def run(content):
            try:
                return lifecycle.prepare_api_receipt(1, self.root, content, '.jpg')
            except receipt_service.DuplicateReceiptFileError:
                return None
        with patch('receipt_service.prepare_receipt', side_effect=prepare), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, (b'one', b'two')))
        winner = next(r for r in results if r is not None)
        self.assertEqual(sum(r is not None for r in results), 1)
        self.assertEqual([p.name for p in self.root.glob('*.jpg')], [winner.filename])

    def test_confirm_delete_prepare_and_old_replay(self):
        receipt = ReceiptResult('Shop', 'groceries', 12, '2026-09-23')
        analysis = receipt_service.ReceiptAnalysis(receipt, None, (), ReceiptContext())
        with patch('receipt_service.analyze_receipt', return_value=analysis):
            first = lifecycle.prepare_api_receipt(1, self.root, b'image', '.jpg')
            result = lifecycle.confirm_api_pending_receipt(1, first.pending_receipt_id, self.root, receipt)
            original = db.get_api_pending_receipt(1, first.pending_receipt_id)
            with self.assertRaises(receipt_service.DuplicateReceiptFileError):
                lifecycle.prepare_api_receipt(1, self.root, b'image', '.jpg')
            expense = db.get_expense_by_file_hash(1, first.file_hash)
            delete_api_expense(1, expense['id'], self.root)
            second = lifecycle.prepare_api_receipt(1, self.root, b'image', '.jpg')
        self.assertNotEqual(first.pending_receipt_id, second.pending_receipt_id)
        self.assertEqual(db.get_api_pending_receipt(1, first.pending_receipt_id), original)
        # Confirm journal is the historical operation result, not the current expense.
        self.assertEqual(lifecycle.confirm_api_pending_receipt(1, first.pending_receipt_id, self.root, receipt), result)
        self.assertEqual(len(db.get_user_expenses(1)), 0)

    def test_rebuild_failure_rolls_back_without_losing_journal(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute('DROP TABLE api_pending_receipts')
            conn.execute(db._PENDING_SCHEMA.format(table='api_pending_receipts').replace(
                'ON DELETE CASCADE', 'ON DELETE CASCADE, UNIQUE(user_id,file_hash)'))
            conn.execute("INSERT INTO api_pending_receipts VALUES ('old',1,'file','file','hash','{}','{}','confirmed','2020','2099','journal')")
        original = db.get_api_pending_receipt(1, 'old')
        class FailingConnection(sqlite3.Connection):
            def execute(self, sql, *args, **kwargs):
                if sql.startswith('ALTER TABLE api_pending_receipts_rebuilt RENAME'):
                    raise sqlite3.OperationalError('simulated interruption')
                return super().execute(sql, *args, **kwargs)
        def connect():
            conn = sqlite3.connect(db.DB_PATH, factory=FailingConnection)
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA foreign_keys=ON')
            return conn
        with patch('db.get_connection', side_effect=connect):
            with self.assertRaises(sqlite3.OperationalError):
                db.init_db()
        self.assertEqual(db.get_api_pending_receipt(1, 'old'), original)
        db.init_db()
        self.assertEqual(db.get_api_pending_receipt(1, 'old'), original)
