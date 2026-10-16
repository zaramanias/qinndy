import hashlib
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import db


class PasswordResetChallengeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            conn.execute("INSERT INTO users(id,username,name,password_hash) VALUES (1,'test','Test','unchanged')")
        self.code = '012345'
        self.digest = hashlib.sha256(self.code.encode()).hexdigest()

    def create(self, cid='one', email='a@example.com', user_id=1):
        db.create_or_replace_password_reset_challenge(
            cid, email, user_id, self.digest, '2020-01-01', '2020-01-02')

    def test_create_schema_and_idempotent_init(self):
        self.create()
        row = db.get_password_reset_challenge('one')
        self.assertEqual(row, dict(id='one', email='a@example.com', user_id=1,
            code_hash=self.digest, created_at='2020-01-01', expires_at='2020-01-02',
            attempts=0, state='pending', completed_at=None))
        self.assertNotIn(self.code, str(row))
        db.init_db()
        self.assertEqual(db.get_password_reset_challenge('one'), row)
        with closing(db.get_connection()) as conn:
            columns = {r['name'] for r in conn.execute('PRAGMA table_info(password_reset_challenges)')}
            self.assertEqual(columns, set(row))
            self.assertTrue(columns.isdisjoint({'code', 'password', 'new_password', 'token'}))
        self.assertIsNone(db.get_password_reset_challenge('missing'))

    def test_nullable_user_and_different_emails_no_normalization(self):
        self.create()
        self.create('two', ' B@Example.com ', None)
        row = db.get_password_reset_challenge('two')
        self.assertEqual(row['email'], ' B@Example.com ')
        self.assertIsNone(row['user_id'])
        self.assertIsNotNone(db.get_password_reset_challenge('one'))

    def test_replace_resets_all_fields(self):
        self.create()
        db.increment_password_reset_challenge_attempts('one')
        db.complete_password_reset_challenge('one', 'finished')
        db.create_or_replace_password_reset_challenge('two', 'a@example.com', None, 'new-hash', 'new', 'expiry')
        self.assertIsNone(db.get_password_reset_challenge('one'))
        self.assertEqual(db.get_password_reset_challenge('two'), dict(id='two', email='a@example.com',
            user_id=None, code_hash='new-hash', created_at='new', expires_at='expiry',
            attempts=0, state='pending', completed_at=None))
        db.mark_password_reset_challenge_delivery_failed('two')
        self.create('three')
        self.assertIsNone(db.get_password_reset_challenge('two'))
        self.assertEqual(db.get_password_reset_challenge('three')['state'], 'pending')

    def test_increment_and_unavailable_states(self):
        self.create()
        self.assertEqual(db.increment_password_reset_challenge_attempts('one'), 1)
        self.assertEqual(db.increment_password_reset_challenge_attempts('one'), 2)
        self.assertIsNone(db.increment_password_reset_challenge_attempts('missing'))
        self.assertTrue(db.mark_password_reset_challenge_delivery_failed('one'))
        self.assertFalse(db.mark_password_reset_challenge_delivery_failed('one'))
        self.assertFalse(db.mark_password_reset_challenge_delivery_failed('missing'))
        self.assertIsNone(db.increment_password_reset_challenge_attempts('one'))
        self.assertIsNone(db.increment_password_reset_challenge_attempts('one', 'delivery_failed'))
        self.assertIsNone(db.get_completed_password_reset_challenge('one'))
        self.assertFalse(db.complete_password_reset_challenge('one', 'finished'))
        self.create('two')
        db.complete_password_reset_challenge('two', 'finished')
        self.assertIsNone(db.increment_password_reset_challenge_attempts('two'))
        self.assertFalse(db.mark_password_reset_challenge_delivery_failed('two'))

    def test_complete_and_replay_do_not_change_password(self):
        self.create()
        self.assertIsNone(db.get_completed_password_reset_challenge('one'))
        self.assertIsNone(db.get_completed_password_reset_challenge('missing'))
        self.assertFalse(db.complete_password_reset_challenge('missing', 'finished'))
        self.assertTrue(db.complete_password_reset_challenge('one', 'finished'))
        self.assertFalse(db.complete_password_reset_challenge('one', 'changed'))
        row = db.get_completed_password_reset_challenge('one')
        self.assertEqual(row, db.get_password_reset_challenge('one'))
        self.assertEqual((row['state'], row['completed_at']), ('used', 'finished'))
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT password_hash FROM users WHERE id=1').fetchone()[0], 'unchanged')
            self.assertEqual(conn.execute('SELECT count(*) FROM password_reset_codes').fetchone()[0], 0)

    def test_foreign_key_set_null_and_states(self):
        self.create()
        with closing(db.get_connection()) as conn, conn:
            conn.execute('DELETE FROM users WHERE id=1')
        self.assertIsNone(db.get_password_reset_challenge('one')['user_id'])
        with closing(db.get_connection()) as conn, conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE password_reset_challenges SET state='invalid'")
        self.assertEqual(db.get_password_reset_challenge('one')['state'], 'pending')

    def test_concurrent_replace(self):
        self.create('old')
        barrier = Barrier(2)
        def replace(cid):
            barrier.wait(timeout=5)
            self.create(cid)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(replace, ('one', 'two')))
        self.assertIsNone(db.get_password_reset_challenge('old'))
        self.assertEqual(sum(db.get_password_reset_challenge(cid) is not None for cid in ('one', 'two')), 1)
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM password_reset_challenges').fetchone()[0], 1)

    def test_concurrent_increments_no_service_policy(self):
        self.create()  # Expired timestamp and >5 attempts are intentionally allowed by storage.
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: db.increment_password_reset_challenge_attempts('one'), range(20)))
        self.assertEqual(sorted(results), list(range(1, 21)))
        self.assertEqual(db.get_password_reset_challenge('one')['attempts'], 20)

    def test_concurrent_complete(self):
        self.create()
        barrier = Barrier(2)
        def complete(timestamp):
            barrier.wait(timeout=5)
            return db.complete_password_reset_challenge('one', timestamp)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(complete, ('first', 'second')))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(db.get_completed_password_reset_challenge('one')['completed_at'],
                         ('first', 'second')[results.index(True)])
