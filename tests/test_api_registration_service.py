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
import api_registration_service as service


class RegistrationServiceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"QINNDY_MAIL_QUEUE_KEY": "", "RESEND_API_KEY": "test-key", "QINNDY_PUBLIC_API_ORIGIN": "https://api.qinndy.com"}))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        patcher = patch('resend_mailer.send_email', return_value=True)
        self.send = patcher.start()
        self.addCleanup(patcher.stop)

    def test_success_hash_code_timestamps(self):
        before = datetime.now(timezone.utc)
        with patch('db.generate_reset_code', return_value='012345'), \
             patch('db.create_or_replace_registration_challenge', wraps=db.create_or_replace_registration_challenge) as create:
            result = service.start_registration(' Test@Example.COM ')
        after = datetime.now(timezone.utc)
        self.send.assert_not_called()
        email_outbox.process_one()
        self.assertEqual(self.send.call_args.args[0], 'test@example.com')
        self.assertIn('012345', self.send.call_args.args[1]['text'])
        row = db.get_registration_challenge(result.challenge_id)
        self.assertEqual(row['email'], 'test@example.com')
        self.assertEqual(create.call_args.args[2], row['code_hash'])
        self.assertTrue(db.verify_password('012345', row['code_hash']))
        self.assertNotIn('012345', str(row))
        self.assertNotIn('012345', str(asdict(result)))
        created = datetime.fromisoformat(row['created_at'])
        self.assertLessEqual(before, created)
        self.assertLessEqual(created, after)
        self.assertEqual(created.utcoffset().total_seconds(), 0)
        self.assertEqual((datetime.fromisoformat(row['expires_at']) - created).total_seconds(), 900)
        self.assertEqual((datetime.fromisoformat(row['resend_after']) - created).total_seconds(), 60)
        self.assertEqual(asdict(result), {'challenge_id': result.challenge_id, 'expires_in': 900, 'resend_after': 60})
        self.assertGreaterEqual(len(result.challenge_id), 43)
        self.assertEqual((row['attempts'], row['state']), (0, 'pending'))

    def test_real_generator_six_digits(self):
        service.start_registration('test@example.com')
        email_outbox.process_one()
        self.assertRegex(self.send.call_args.args[1]['text'], r'\b[0-9]{6}\b')

    def test_invalid_and_existing_before_send(self):
        for email in ('', 'bad', None):
            with self.assertRaises(service.RegistrationValidationError):
                service.start_registration(email)
        with closing(db.get_connection()) as conn, conn:
            conn.execute("INSERT INTO users(username,email,name,password_hash) VALUES ('legacy','test@example.com','Test','unused')")
        result = service.start_registration(' TEST@EXAMPLE.COM ')
        self.assertEqual(result.expires_in, 900)
        self.assertEqual(result.resend_after, 60)
        self.assertTrue(result.challenge_id)
        self.send.assert_not_called()
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM registration_challenges').fetchone()[0], 0)

    def test_resend_persistent_limit_and_replacement(self):
        with patch('db.time.time', return_value=2000000000):
            first = service.start_registration('test@example.com')
            db.increment_registration_challenge_attempts(first.challenge_id)
            with self.assertRaises(service.RegistrationRateLimitError):
                service.start_registration(' TEST@EXAMPLE.COM ')
        with patch('db.time.time', return_value=2000000061):
            second = service.start_registration('test@example.com')
        self.assertIsNone(db.get_registration_challenge(first.challenge_id))
        self.assertEqual(db.get_registration_challenge(second.challenge_id)['attempts'], 0)
        self.assertEqual(self.send.call_count, 0)

    def test_three_per_fifteen_minutes(self):
        for offset in (0, 61, 122):
            with patch('db.time.time', return_value=2000000000 + offset):
                service.start_registration('test@example.com')
        db.init_db()  # Persistence is independent of the service instance/call.
        with patch('db.time.time', return_value=2000000183):
            with self.assertRaises(service.RegistrationRateLimitError):
                service.start_registration('test@example.com')
        self.assertEqual(self.send.call_count, 0)

    def test_delivery_false_and_exception_spend_quota(self):
        for email, side_effect in [('a@example.com', None), ('b@example.com', OSError('private'))]:
            self.send.return_value = False
            self.send.side_effect = side_effect
            service.start_registration(email)
            email_outbox.process_one()
            with closing(db.get_connection()) as conn:
                row = dict(conn.execute('SELECT * FROM registration_challenges WHERE email=?', (email,)).fetchone())
                self.assertEqual(conn.execute("SELECT count(*) FROM auth_attempts WHERE identity=? AND scope='registration'", (email,)).fetchone()[0], 1)
            self.assertEqual(row['state'], 'pending')
            with self.assertRaises(service.RegistrationRateLimitError):
                service.start_registration(email)

    def test_failed_resend_does_not_restore_old_code(self):
        with patch('db.time.time', return_value=2000000000):
            first = service.start_registration('test@example.com')
        self.send.return_value = False
        with patch('db.time.time', return_value=2000000061):
            service.start_registration('test@example.com')
        self.assertIsNone(db.get_registration_challenge(first.challenge_id))
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT state FROM registration_challenges').fetchone()[0], 'pending')


class RegistrationVerifyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        from datetime import timedelta
        now = datetime.now(timezone.utc)
        db.create_or_replace_registration_challenge(
            'challenge', 'verified@example.com', db.hash_password('012345'),
            now.isoformat(), (now + timedelta(seconds=900)).isoformat(), now.isoformat())

    def verify(self, **kwargs):
        args = dict(challenge_id='challenge', code='012345', name=' Test ', password='secret-password')
        args.update(kwargs)
        return service.verify_registration(**args)

    def users(self):
        with closing(db.get_connection()) as conn:
            return [dict(row) for row in conn.execute('SELECT * FROM users')]

    def test_success_and_replay(self):
        self.assertEqual(asdict(self.verify()), {'status': 'ok'})
        user, = self.users()
        self.assertEqual((user['email'], user['username'], user['name']),
                         ('verified@example.com', 'verified@example.com', 'Test'))
        self.assertTrue(db.verify_password('secret-password', user['password_hash']))
        row = db.get_registration_challenge('challenge')
        self.assertEqual((row['state'], row['completed_user_id']), ('used', user['id']))
        self.assertNotIn('secret-password', str(row) + str(user))
        self.assertNotIn('012345', str(row) + str(user))
        with patch('db.verify_password', side_effect=AssertionError('must not verify twice')):
            self.assertEqual(self.verify().status, 'ok')
        self.assertEqual(len(self.users()), 1)

    def test_wrong_attempts_stop_at_five(self):
        for count in range(1, 6):
            with self.assertRaises(service.RegistrationCodeError):
                self.verify(code='999999')
            self.assertEqual(db.get_registration_challenge('challenge')['attempts'], count)
        with patch('db.verify_password', side_effect=AssertionError('locked')):
            with self.assertRaises(service.RegistrationChallengeError):
                self.verify()
        self.assertEqual(db.get_registration_challenge('challenge')['attempts'], 5)
        self.assertEqual(self.users(), [])

    def test_validation_does_not_spend_attempts(self):
        for changes in ({'code': ''}, {'code': '12345'}, {'code': 123456}, {'code': '１２３４５６'},
                        {'name': ' '}, {'password': 'short'}, {'password': 'я' * 37},
                        {'password': None}, {'challenge_id': ''}):
            with self.assertRaises(service.RegistrationValidationError):
                self.verify(**changes)
        self.assertEqual(db.get_registration_challenge('challenge')['attempts'], 0)

    def test_unavailable(self):
        with self.assertRaises(service.RegistrationChallengeError):
            self.verify(challenge_id='unknown')
        with closing(db.get_connection()) as conn, conn:
            conn.execute("UPDATE registration_challenges SET expires_at='2000-01-01T00:00:00+00:00'")
        with self.assertRaises(service.RegistrationChallengeError):
            self.verify()
        db.mark_registration_challenge_delivery_failed('challenge')
        with self.assertRaises(service.RegistrationChallengeError):
            self.verify()
        self.assertEqual(self.users(), [])

    def test_concurrent_correct(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        barrier = Barrier(2)
        original = db.complete_registration_with_user
        def complete(*args):
            barrier.wait(timeout=10)
            return original(*args)
        with patch.object(db, 'complete_registration_with_user', side_effect=complete):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: self.verify(), range(2)))
        self.assertEqual([r.status for r in results], ['ok', 'ok'])
        self.assertEqual(len(self.users()), 1)

    def test_concurrent_wrong_capped(self):
        from concurrent.futures import ThreadPoolExecutor
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE registration_challenges SET attempts=4')
        def attempt(_):
            try:
                self.verify(code='999999')
            except (service.RegistrationCodeError, service.RegistrationChallengeError):
                pass
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(attempt, range(4)))
        self.assertEqual(db.get_registration_challenge('challenge')['attempts'], 5)

    def test_email_taken(self):
        self.assertTrue(db.register_user('Existing', 'existing-password', 'verified@example.com')[0])
        before = self.users()
        with self.assertRaises(service.RegistrationEmailExistsError):
            self.verify()
        self.assertEqual(self.users(), before)
        self.assertEqual(db.get_registration_challenge('challenge')['state'], 'pending')

    def test_rollback_after_insert(self):
        import sqlite3
        with closing(db.get_connection()) as conn, conn:
            conn.execute("""CREATE TRIGGER fail_completion BEFORE UPDATE OF state ON registration_challenges
                WHEN NEW.state='used' BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.verify()
        self.assertEqual(self.users(), [])
        self.assertEqual(db.get_registration_challenge('challenge')['state'], 'pending')

    def test_final_transaction_rechecks(self):
        original = db.complete_registration_with_user
        for assignment in ("attempts=5", "expires_at='2000-01-01T00:00:00+00:00'", "code_hash='replaced'"):
            with self.subTest(assignment=assignment):
                def complete(*args):
                    with closing(db.get_connection()) as conn, conn:
                        conn.execute('UPDATE registration_challenges SET ' + assignment)
                    return original(*args)
                with patch.object(db, 'complete_registration_with_user', side_effect=complete):
                    with self.assertRaises(service.RegistrationChallengeError):
                        self.verify()
                self.assertEqual(self.users(), [])
                from datetime import timedelta
                with closing(db.get_connection()) as conn, conn:
                    conn.execute('UPDATE registration_challenges SET attempts=0,expires_at=?,code_hash=?',
                                 ((datetime.now(timezone.utc)+timedelta(seconds=900)).isoformat(), db.hash_password('012345')))
