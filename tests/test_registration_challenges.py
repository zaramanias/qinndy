import hashlib
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import db


class RegistrationChallengeTests(unittest.TestCase):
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
                             (uid, str(uid), 'Test', 'unused'))
        self.code = '012345'
        self.digest = hashlib.sha256(self.code.encode()).hexdigest()

    def create(self, cid='one', email='a@example.com'):
        db.create_or_replace_registration_challenge(cid, email, self.digest, '2020-01-01', '2020-01-02', '2020-01-01T00:01:00')

    def test_create_schema_and_idempotent_init(self):
        self.create()
        row = db.get_registration_challenge('one')
        self.assertEqual(row, dict(id='one', email='a@example.com', code_hash=self.digest,
            created_at='2020-01-01', expires_at='2020-01-02', resend_after='2020-01-01T00:01:00',
            attempts=0, state='pending', completed_user_id=None))
        self.assertNotIn(self.code, str(row))
        db.init_db()
        self.assertEqual(db.get_registration_challenge('one'), row)
        with closing(db.get_connection()) as conn:
            self.assertEqual({r['name'] for r in conn.execute('PRAGMA table_info(registration_challenges)')}, set(row))
        self.assertIsNone(db.get_registration_challenge('missing'))

    def test_replace_resets_all_state(self):
        self.create()
        db.increment_registration_challenge_attempts('one')
        db.complete_registration_challenge('one', 1)
        db.create_or_replace_registration_challenge('two', 'a@example.com', 'new-hash', 'new', 'expiry', 'resend')
        self.assertIsNone(db.get_registration_challenge('one'))
        row = db.get_registration_challenge('two')
        self.assertEqual((row['attempts'], row['state'], row['completed_user_id']), (0, 'pending', None))
        self.assertEqual((row['code_hash'], row['created_at'], row['expires_at'], row['resend_after']),
                         ('new-hash', 'new', 'expiry', 'resend'))
        db.mark_registration_challenge_delivery_failed('two')
        self.create('three')
        self.assertEqual(db.get_registration_challenge('three')['state'], 'pending')

    def test_different_emails_and_no_normalization(self):
        self.create()
        self.create('two', ' B@Example.com ')
        self.assertEqual(db.get_registration_challenge('two')['email'], ' B@Example.com ')
        self.assertIsNotNone(db.get_registration_challenge('one'))

    def test_increments_and_unavailable_states(self):
        self.create()
        self.assertEqual(db.increment_registration_challenge_attempts('one'), 1)
        self.assertEqual(db.increment_registration_challenge_attempts('one'), 2)
        self.assertIsNone(db.increment_registration_challenge_attempts('missing'))
        self.assertTrue(db.mark_registration_challenge_delivery_failed('one'))
        self.assertFalse(db.mark_registration_challenge_delivery_failed('one'))
        self.assertIsNone(db.increment_registration_challenge_attempts('one'))
        self.assertIsNone(db.increment_registration_challenge_attempts('one', 'delivery_failed'))
        self.assertFalse(db.complete_registration_challenge('one', 1))
        self.assertIsNone(db.get_completed_registration_user_id('one'))
        self.create('two')
        db.complete_registration_challenge('two', 1)
        self.assertIsNone(db.increment_registration_challenge_attempts('two'))
        self.assertFalse(db.mark_registration_challenge_delivery_failed('two'))

    def test_complete_replay_and_foreign_key(self):
        self.create()
        self.assertIsNone(db.get_completed_registration_user_id('one'))
        self.assertIsNone(db.get_completed_registration_user_id('missing'))
        self.assertTrue(db.complete_registration_challenge('one', 1))
        self.assertFalse(db.complete_registration_challenge('one', 2))
        self.assertEqual(db.get_completed_registration_user_id('one'), 1)
        with closing(db.get_connection()) as conn, conn:
            conn.execute('DELETE FROM users WHERE id=1')
        self.assertEqual(db.get_registration_challenge('one')['state'], 'used')
        self.assertIsNone(db.get_completed_registration_user_id('one'))

    def test_concurrent_replace(self):
        self.create('old')
        barrier = Barrier(2)
        def replace(cid):
            barrier.wait(timeout=5)
            self.create(cid)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(replace, ('one', 'two')))
        self.assertIsNone(db.get_registration_challenge('old'))
        self.assertEqual(sum(db.get_registration_challenge(cid) is not None for cid in ('one', 'two')), 1)
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM registration_challenges').fetchone()[0], 1)

    def test_concurrent_increments(self):
        self.create()
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: db.increment_registration_challenge_attempts('one'), range(20)))
        self.assertEqual(sorted(results), list(range(1, 21)))
        self.assertEqual(db.get_registration_challenge('one')['attempts'], 20)

    def test_concurrent_complete(self):
        self.create()
        barrier = Barrier(2)
        def complete(uid):
            barrier.wait(timeout=5)
            return db.complete_registration_challenge('one', uid)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(complete, (1, 2)))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(db.get_completed_registration_user_id('one'), (1, 2)[results.index(True)])
