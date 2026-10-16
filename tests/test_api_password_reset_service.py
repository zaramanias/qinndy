import tempfile
import os
import email_outbox
import unittest
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import db
import api_password_reset_service as service


class PasswordResetStartTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"QINNDY_MAIL_QUEUE_KEY": "", "RESEND_API_KEY": "test-key", "QINNDY_PUBLIC_API_ORIGIN": "https://api.qinndy.com"}))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            conn.execute("INSERT INTO users(id,username,email,name,password_hash) VALUES (1,'legacy',' User@Example.com ','User','unchanged')")
        patcher = patch('resend_mailer.send_email', return_value=True)
        self.send = patcher.start()
        self.addCleanup(patcher.stop)

    def test_normalization_hash_and_ttl(self):
        before = datetime.now(timezone.utc)
        with patch('db.generate_reset_code', return_value='012345'), patch.object(
                db, 'create_or_replace_password_reset_challenge', wraps=db.create_or_replace_password_reset_challenge) as create:
            result = service.start_password_reset(' USER@Example.com ')
        after = datetime.now(timezone.utc)
        self.send.assert_not_called()
        email_outbox.process_one()
        row = db.get_password_reset_challenge(result.challenge_id)
        self.assertEqual((row['email'], row['user_id']), ('user@example.com', 1))
        self.assertEqual(self.send.call_args.args[0], 'user@example.com')
        self.assertIn('012345', self.send.call_args.args[1]['text'])
        self.assertEqual(create.call_args.args[3], row['code_hash'])
        self.assertTrue(row['code_hash'].startswith('$2'))
        self.assertTrue(db.verify_password('012345', row['code_hash']))
        self.assertNotIn('012345', str(row) + str(asdict(result)))
        self.assertEqual(asdict(result), {'challenge_id': result.challenge_id, 'expires_in': 900})
        self.assertGreaterEqual(len(result.challenge_id), 43)
        created = datetime.fromisoformat(row['created_at'])
        self.assertLessEqual(before, created)
        self.assertLessEqual(created, after)
        self.assertEqual(created.utcoffset().total_seconds(), 0)
        self.assertEqual((datetime.fromisoformat(row['expires_at'])-created).total_seconds(), 900)
        self.assertEqual((row['attempts'], row['state']), (0, 'pending'))

    def test_invalid_email(self):
        for email in (None, '', 'invalid', 'a b@example.com'):
            with self.assertRaises(service.PasswordResetValidationError):
                service.start_password_reset(email)
        self.send.assert_not_called()
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM auth_attempts').fetchone()[0], 0)

    def test_unknown_and_existing_same_contract(self):
        existing = service.start_password_reset('user@example.com')
        self.send.reset_mock()
        unknown = service.start_password_reset('unknown@example.com')
        self.send.assert_not_called()
        self.assertIsNone(db.get_password_reset_challenge(unknown.challenge_id)['user_id'])
        self.assertEqual(set(asdict(existing)), set(asdict(unknown)))
        self.assertEqual(existing.expires_in, unknown.expires_in)
        self.assertNotEqual(existing.challenge_id, unknown.challenge_id)

    def test_ambiguous_legacy_email(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute("INSERT INTO users(username,email,name,password_hash) VALUES ('other','user@example.com','Other','unchanged')")
        result = service.start_password_reset('user@example.com')
        self.assertIsNone(db.get_password_reset_challenge(result.challenge_id)['user_id'])
        self.assertEqual(set(asdict(result)), {'challenge_id', 'expires_in'})
        self.send.assert_not_called()

    def test_real_code_six_digits(self):
        service.start_password_reset('user@example.com')
        email_outbox.process_one()
        self.assertRegex(self.send.call_args.args[1]['text'], r'\b[0-9]{6}\b')

    def test_persistent_shared_limit_without_cooldown(self):
        with patch('db.time.time', return_value=2000000000):
            self.assertTrue(db.allow_auth_attempt('reset_send', 'user@example.com', 3, 900))
            service.start_password_reset('user@example.com')
            service.start_password_reset('user@example.com')
            db.init_db()
            with self.assertRaises(service.PasswordResetRateLimitError):
                service.start_password_reset(' USER@EXAMPLE.COM ')
        self.assertEqual(self.send.call_count, 0)
        with patch('db.time.time', return_value=2000000901):
            service.start_password_reset('user@example.com')

    def test_unknown_limit(self):
        for _ in range(3):
            service.start_password_reset('unknown@example.com')
        with self.assertRaises(service.PasswordResetRateLimitError):
            service.start_password_reset('unknown@example.com')
        self.send.assert_not_called()

    def test_resend_invalidates_and_resets(self):
        first = service.start_password_reset('user@example.com')
        db.increment_password_reset_challenge_attempts(first.challenge_id)
        second = service.start_password_reset('user@example.com')
        self.assertIsNone(db.get_password_reset_challenge(first.challenge_id))
        self.assertEqual(db.get_password_reset_challenge(second.challenge_id)['attempts'], 0)
        self.assertNotEqual(first.challenge_id, second.challenge_id)

    def test_delivery_failure_safe_result_and_quota(self):
        old = service.start_password_reset('user@example.com')
        for failure in (False, OSError('private SMTP details')):
            self.send.return_value = False
            self.send.side_effect = failure if isinstance(failure, Exception) else None
            result = service.start_password_reset('user@example.com')
            self.assertEqual(set(asdict(result)), {'challenge_id', 'expires_in'})
            self.assertEqual(result.expires_in, 900)
            self.assertEqual(db.get_password_reset_challenge(result.challenge_id)['state'], 'pending')
            self.assertIsNone(db.get_password_reset_challenge(old.challenge_id))
            old = result
        with self.assertRaises(service.PasswordResetRateLimitError):
            service.start_password_reset('user@example.com')
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM auth_attempts WHERE scope='reset_send'").fetchone()[0], 3)
            self.assertEqual(conn.execute('SELECT password_hash FROM users WHERE id=1').fetchone()[0], 'unchanged')
            self.assertEqual(conn.execute('SELECT count(*) FROM password_reset_codes').fetchone()[0], 0)


class PasswordResetVerifyTests(unittest.TestCase):
    def setUp(self):
        from datetime import timedelta
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        db.register_user('User', 'old-password', 'user@example.com')
        self.uid = db.get_password_reset_user_id('user@example.com')
        self.hash = db.hash_password('012345')
        now = datetime.now(timezone.utc)
        self.expiry = (now + timedelta(seconds=900)).isoformat()
        db.create_or_replace_password_reset_challenge('one', 'user@example.com', self.uid,
                                                     self.hash, now.isoformat(), self.expiry)
        self.token = db.create_user_session(self.uid, 'fp')
        from api_auth import issue_api_token
        self.api_token = issue_api_token(self.uid)['access_token']
        db.create_password_reset_code('user@example.com')

    def verify(self, **kwargs):
        args = dict(challenge_id='one', code='012345', new_password='new-password')
        args.update(kwargs)
        return service.verify_password_reset(**args)

    def password_hash(self):
        with closing(db.get_connection()) as conn:
            return conn.execute('SELECT password_hash FROM users WHERE id=?', (self.uid,)).fetchone()[0]

    def count(self, table):
        with closing(db.get_connection()) as conn:
            return conn.execute('SELECT count(*) FROM ' + table).fetchone()[0]

    def test_success_revokes_and_invalidates(self):
        from api_auth import issue_api_token, resolve_api_token
        db.create_user_session(self.uid, 'other')
        issue_api_token(self.uid)
        db.create_or_replace_password_reset_challenge('other', 'former@example.com', self.uid,
                                                     self.hash, 'now', self.expiry)
        self.assertEqual(asdict(self.verify()), {'status': 'ok'})
        self.assertIsNone(db.authenticate('user@example.com', 'old-password'))
        self.assertIsNotNone(db.authenticate('user@example.com', 'new-password'))
        row = db.get_password_reset_challenge('one')
        self.assertEqual(row['state'], 'used')
        self.assertIsNotNone(datetime.fromisoformat(row['completed_at']).tzinfo)
        self.assertEqual(self.count('user_sessions'), 0)
        self.assertEqual(self.count('api_sessions'), 0)
        self.assertIsNone(resolve_api_token(self.api_token))
        self.assertIsNone(db.validate_session(self.token, 'fp'))
        self.assertEqual(self.count('password_reset_codes'), 0)
        self.assertIsNone(db.get_password_reset_challenge('other'))
        self.assertNotIn('new-password', str(row) + self.password_hash())
        self.assertNotIn('012345', str(row) + self.password_hash())

    def test_wrong_and_malformed_attempts(self):
        for i, code in enumerate(('999999', '', '123', None, '１２３４５６'), 1):
            with self.assertRaises(service.PasswordResetCodeError):
                self.verify(code=code)
            self.assertEqual(db.get_password_reset_challenge('one')['attempts'], i)
            self.assertEqual(self.count('auth_attempts'), i)
        with patch('db.verify_password', side_effect=AssertionError('locked')):
            with self.assertRaises(service.PasswordResetChallengeError):
                self.verify()
        self.assertEqual(db.get_password_reset_challenge('one')['attempts'], 5)
        self.assertEqual(self.count('auth_attempts'), 5)

    def test_invalid_password_no_attempts(self):
        for password in ('short', 'я'*37, None):
            with self.assertRaises(service.PasswordResetValidationError):
                self.verify(new_password=password)
        self.assertEqual(self.count('auth_attempts'), 0)
        self.assertEqual(db.get_password_reset_challenge('one')['attempts'], 0)

    def test_shared_verify_rate_limit(self):
        for _ in range(5):
            self.assertTrue(db.allow_auth_attempt('reset_verify', 'user@example.com', 5, 900))
        with self.assertRaises(service.PasswordResetRateLimitError):
            self.verify()
        self.assertEqual(db.get_password_reset_challenge('one')['attempts'], 0)

    def test_unavailable(self):
        before = self.password_hash()
        with self.assertRaises(service.PasswordResetChallengeError):
            self.verify(challenge_id='unknown')
        for clause in ("expires_at='2000-01-01T00:00:00+00:00'", "state='delivery_failed'"):
            with closing(db.get_connection()) as conn, conn:
                conn.execute('UPDATE password_reset_challenges SET expires_at=?, state=?', (self.expiry, 'pending'))
                conn.execute('UPDATE password_reset_challenges SET ' + clause)
            with self.assertRaises(service.PasswordResetChallengeError):
                self.verify()
        self.assertEqual(self.password_hash(), before)

    def test_replay_preserves_new_sessions(self):
        from api_auth import issue_api_token, resolve_api_token
        self.verify()
        before = self.password_hash()
        token = issue_api_token(self.uid)['access_token']
        streamlit = db.create_user_session(self.uid, 'fp')
        with patch('db.hash_password', side_effect=AssertionError('replay must not hash')):
            with self.assertRaises(service.PasswordResetChallengeError):
                self.verify(new_password='different-password')
        self.assertEqual(self.password_hash(), before)
        self.assertEqual(resolve_api_token(token), self.uid)
        self.assertIsNotNone(db.validate_session(streamlit, 'fp'))

    def test_concurrent_correct_changes_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        with closing(db.get_connection()) as conn, conn:
            conn.execute('CREATE TABLE password_updates (value INTEGER)')
            conn.execute('CREATE TRIGGER count_updates AFTER UPDATE OF password_hash ON users BEGIN INSERT INTO password_updates VALUES (1); END')
        barrier = Barrier(2)
        original = db.complete_password_reset_with_challenge
        def complete(*args, **kwargs):
            barrier.wait(timeout=10)
            return original(*args, **kwargs)
        with patch.object(db, 'complete_password_reset_with_challenge', side_effect=complete):
            with ThreadPoolExecutor(max_workers=2) as pool:
                def verify_once(_):
                    try:
                        return self.verify().status
                    except service.PasswordResetChallengeError:
                        return 'rejected'
                results = list(pool.map(verify_once, range(2)))
        self.assertEqual(sorted(results), ['ok', 'rejected'])
        self.assertEqual(self.count('password_updates'), 1)

    def test_null_user_safe_success(self):
        before = self.password_hash()
        db.create_or_replace_password_reset_challenge('fake', 'unknown@example.com', None,
                                                     self.hash, 'now', self.expiry)
        self.assertEqual(self.verify(challenge_id='fake').status, 'ok')
        self.assertEqual(db.get_password_reset_challenge('fake')['state'], 'used')
        self.assertEqual(self.password_hash(), before)
        self.assertEqual(self.count('users'), 1)
        self.assertEqual(self.count('api_sessions'), 1)

    def test_transaction_failure_rolls_everything_back(self):
        import sqlite3
        before = self.password_hash()
        with closing(db.get_connection()) as conn, conn:
            conn.execute("CREATE TRIGGER fail_reset BEFORE UPDATE OF state ON password_reset_challenges WHEN NEW.state='used' BEGIN SELECT RAISE(ABORT, 'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.verify()
        self.assertEqual(self.password_hash(), before)
        self.assertEqual(self.count('user_sessions'), 1)
        self.assertEqual(self.count('api_sessions'), 1)
        self.assertEqual(self.count('password_reset_codes'), 1)
        self.assertEqual(db.get_password_reset_challenge('one')['state'], 'pending')

    def test_atomic_attempt_cap(self):
        from concurrent.futures import ThreadPoolExecutor
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE password_reset_challenges SET attempts=4')
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: db.increment_password_reset_challenge_attempts('one', max_attempts=5), range(4)))
        self.assertEqual(results.count(5), 1)
        self.assertEqual(results.count(None), 3)

    def test_final_transaction_rechecks(self):
        before = self.password_hash()
        original = db.complete_password_reset_with_challenge
        for clause in ("attempts=5", "code_hash='changed'", "expires_at='2000-01-01T00:00:00+00:00'"):
            def complete(*args, **kwargs):
                with closing(db.get_connection()) as conn, conn:
                    conn.execute('UPDATE password_reset_challenges SET ' + clause)
                return original(*args, **kwargs)
            with patch.object(db, 'complete_password_reset_with_challenge', side_effect=complete):
                with self.assertRaises(service.PasswordResetChallengeError):
                    self.verify()
            self.assertEqual(self.password_hash(), before)
            with closing(db.get_connection()) as conn, conn:
                conn.execute('UPDATE password_reset_challenges SET attempts=0, code_hash=?, expires_at=?', (self.hash, self.expiry))
        with closing(db.get_connection()) as conn, conn:
            conn.execute("UPDATE users SET email='changed@example.com'")
        with self.assertRaises(service.PasswordResetChallengeError):
            self.verify()
        self.assertEqual(self.password_hash(), before)
