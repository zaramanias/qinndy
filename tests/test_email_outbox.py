"""Queue regressions: no real provider, production database or proxy involved."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from api_app import app
from api_auth import limit_registration_source
import api_password_reset_service as reset
import api_registration_service as registration
import db
import email_links
import email_outbox as outbox


class OutboxTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, 'DB_PATH', str(Path(folder) / 'test.db')))
        self.enterContext(patch.dict(os.environ, {
            'RESEND_API_KEY': 'test-secret-key', 'QINNDY_MAIL_QUEUE_KEY': '',
            'QINNDY_PUBLIC_API_ORIGIN': 'https://api.qinndy.com', 'QINNDY_EMAIL_LANGUAGE': 'en',
        }))
        self.start_patch = self.enterContext(patch.object(outbox.MailWorker, 'start'))
        self.send = self.enterContext(patch('resend_mailer.send_email', return_value=True))
        self.client = self.enterContext(TestClient(app))
        db.register_user('User', 'old-password', 'user@example.com')

    def job(self, cid, kind='reset'):
        with closing(db.get_connection()) as conn:
            return dict(conn.execute('SELECT * FROM email_outbox WHERE id=?', (kind + '/' + cid,)).fetchone())

    def due(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute("UPDATE email_outbox SET available_at=0 WHERE state='pending'")

    def start_reset(self, email):
        return self.client.post('/auth/password-reset/start', json={'email': email})

    def test_http_path_never_looks_up_reset_account_or_calls_provider(self):
        statements = []
        original = db.get_connection
        def connection():
            conn = original()
            conn.set_trace_callback(statements.append)
            return conn
        with patch.object(db, 'get_connection', side_effect=connection):
            responses = [self.start_reset(email) for email in ('user@example.com', 'unknown@example.com')]
        self.assertEqual([r.status_code for r in responses], [200, 200])
        self.assertEqual(set(responses[0].json()), set(responses[1].json()))
        self.assertFalse(any('from users' in sql.lower() for sql in statements))
        self.send.assert_not_called()
        for response in responses:
            cid = response.json()['challenge_id']
            self.assertEqual(self.job(cid)['state'], 'pending')
            self.assertIsNone(db.get_password_reset_challenge(cid)['user_id'])
        outbox.process_one()
        outbox.process_one()
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(self.send.call_args.args[0], 'user@example.com')

    def test_slow_provider_does_not_block_reset_registration_or_welcome_http(self):
        reset.start_password_reset('user@example.com')
        entered, release = Event(), Event()
        def slow_send(*args, **kwargs):
            entered.set()
            release.wait(10)
            return True
        self.send.side_effect = slow_send
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(outbox.process_one)
            try:
                self.assertTrue(entered.wait(2))
                started = time.monotonic()
                for email in ('user@example.com', 'missing@example.com'):
                    self.assertEqual(self.start_reset(email).status_code, 200)
                with patch('db.generate_reset_code', return_value='123456'):
                    response = self.client.post('/auth/register/start', json={'email': 'new@example.com'})
                self.assertEqual(response.status_code, 200)
                confirmation = self.client.post('/auth/register/verify', json={
                    'challenge_id': response.json()['challenge_id'], 'code': '123456',
                    'name': 'New', 'password': 'new-password'})
                self.assertEqual(confirmation.status_code, 200)
                # The provider remains blocked while all HTTP operations have finished.
                self.assertFalse(future.done())
                self.assertLess(time.monotonic() - started, 5)
            finally:
                release.set()
            self.assertTrue(future.result(timeout=2))

    def test_failed_provider_same_start_verify_messages_and_limits(self):
        ids = [self.start_reset(email).json()['challenge_id']
               for email in ('user@example.com', 'missing@example.com')]
        self.send.side_effect = TimeoutError('PRIVATE_PROVIDER_TOKEN')
        with self.assertLogs('email_outbox', level='WARNING') as logs, patch.object(outbox, 'MAX_ATTEMPTS', 1):
            outbox.process_one()
            outbox.process_one()
        self.assertNotIn('PRIVATE_PROVIDER_TOKEN', str(logs.output))
        self.assertEqual(self.job(ids[0])['state'], 'failed')
        self.assertEqual(self.job(ids[1])['state'], 'cancelled')
        for attempt in range(6):
            results = [self.client.post('/auth/password-reset/verify', json={
                'challenge_id': cid, 'code': 'not-a-code', 'new_password': 'new-password'}) for cid in ids]
            self.assertEqual([r.status_code for r in results], [400, 400] if attempt < 5 else [429, 429])
            self.assertEqual(results[0].json(), results[1].json())
        for cid in ids:
            self.assertEqual(db.get_password_reset_challenge(cid)['attempts'], 5)
        self.assertIsNotNone(db.authenticate('user@example.com', 'old-password'))
        now=__import__('time').time()
        for email in ('user@example.com', 'missing@example.com'):
            for i in (1, 2):
                with patch('db.time.time', return_value=now+i*61):
                    self.assertEqual(self.start_reset(email).status_code, 200)
            with patch('db.time.time', return_value=now+183):
                self.assertEqual(self.start_reset(email).status_code, 429)

    def test_queue_stores_ciphertext_and_retry_keeps_exact_message(self):
        with patch('db.generate_reset_code', return_value='123456'):
            result = reset.start_password_reset('user@example.com')
        before = self.job(result.challenge_id)
        payload = json.loads(outbox.cipher().decrypt(before['payload'].encode()))
        token = payload['message']['html'].split('/auth/email/reset#')[1].split(chr(34))[0]
        self.assertIn('https://api.qinndy.com/auth/email/reset#', payload['message']['html'])
        with closing(db.get_connection()) as conn:
            dump = '\n'.join(conn.iterdump())
        for secret in ('test-secret-key', token, '123456', 'old-password'):
            self.assertNotIn(secret, dump)
        self.send.return_value = False
        outbox.process_one()
        first = self.send.call_args
        self.assertEqual(self.job(result.challenge_id)['state'], 'pending')
        db.init_db()  # Durable job remains across startup, with the same ciphertext.
        self.assertEqual(self.job(result.challenge_id)['payload'], before['payload'])
        self.due()
        self.send.return_value = True
        with patch.dict(os.environ, {'RESEND_FROM_EMAIL': 'changed@example.com', 'QINNDY_EMAIL_LANGUAGE': 'es'}):
            outbox.process_one()
        self.assertEqual(self.send.call_args, first)
        self.assertEqual(self.job(result.challenge_id)['state'], 'sent')
        self.assertIsNone(self.job(result.challenge_id)['payload'])

    def test_concurrent_workers_claim_once(self):
        reset.start_password_reset('user@example.com')
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(lambda _: outbox.process_one(), range(4))).count(True), 1)
        self.send.assert_called_once()

    def test_crashed_worker_recovered_with_same_idempotency_key(self):
        result = reset.start_password_reset('user@example.com')
        # Simulate accepted provider request followed by process loss before acknowledgment.
        with patch.object(outbox, '_finish', side_effect=RuntimeError('crashed')):
            with self.assertRaises(RuntimeError):
                outbox.process_one()
        first = self.send.call_args
        self.assertEqual(self.job(result.challenge_id)['state'], 'sending')
        self.assertFalse(outbox.process_one())
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE email_outbox SET lease_until=0')
        db.init_db()
        outbox.process_one()
        self.assertEqual(self.send.call_args, first)
        self.assertEqual(self.job(result.challenge_id)['state'], 'sent')

    def test_stale_lease_cannot_send_or_acknowledge_reclaimed_job(self):
        result = reset.start_password_reset('user@example.com')
        old = outbox._claim()
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE email_outbox SET lease_until=0')
        new = outbox._claim()
        self.assertFalse(outbox._eligible(old))
        outbox._finish(old, 'sent')
        self.assertEqual(self.job(result.challenge_id)['lease'], new['lease'])
        self.assertTrue(outbox._eligible(new))

    def test_fresh_process_loads_config_before_resuming_queue(self):
        import subprocess
        import sys
        code = """
import os
import dotenv
os.environ.pop('RESEND_API_KEY', None)
def load_config(*args, **kwargs):
    os.environ['RESEND_API_KEY'] = 'isolated-test-key'
dotenv.load_dotenv = load_config
import email_outbox
assert os.environ['RESEND_API_KEY'] == 'isolated-test-key'
assert email_outbox.cipher()
"""
        result = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True,
                                cwd=Path(__file__).resolve().parents[1], timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_retries_bounded_and_expiry_removes_payload(self):
        result = reset.start_password_reset('user@example.com')
        self.send.return_value = False
        with patch.object(outbox, 'MAX_ATTEMPTS', 2):
            outbox.process_one()
            self.assertFalse(outbox.process_one())
            self.due()
            outbox.process_one()
        self.assertEqual(self.job(result.challenge_id)['state'], 'failed')
        self.assertIsNone(self.job(result.challenge_id)['payload'])
        self.assertFalse(outbox.process_one())
        second = reset.start_password_reset('user@example.com')
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE email_outbox SET expires_at=? WHERE challenge_id=?',
                         (time.time() - 1, second.challenge_id))
        self.assertFalse(outbox.process_one())
        self.assertEqual(self.job(second.challenge_id)['state'], 'expired')
        self.assertIsNone(self.job(second.challenge_id)['payload'])
        self.assertEqual(self.send.call_count, 2)

    def test_superseded_jobs_are_not_sent_and_old_tokens_rejected(self):
        first = reset.start_password_reset('user@example.com')
        payload = json.loads(outbox.cipher().decrypt(self.job(first.challenge_id)['payload'].encode()))
        token = payload['message']['html'].split('/auth/email/reset#')[1].split(chr(34))[0]
        second = reset.start_password_reset('user@example.com')
        outbox.process_one()
        self.send.assert_not_called()
        self.assertEqual(self.job(first.challenge_id)['state'], 'cancelled')
        outbox.process_one()
        self.send.assert_called_once()
        response = self.client.post('/auth/email/reset', json={'token': token, 'password': 'new-password'})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.job(second.challenge_id)['state'], 'sent')

    def test_queue_insert_failure_rolls_back_challenge_and_link(self):
        first = reset.start_password_reset('user@example.com')
        with closing(db.get_connection()) as conn, conn:
            conn.execute("""CREATE TRIGGER fail_enqueue BEFORE INSERT ON email_outbox
                BEGIN SELECT RAISE(ABORT, 'test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            reset.start_password_reset('user@example.com')
        self.assertIsNotNone(db.get_password_reset_challenge(first.challenge_id))
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM email_links').fetchone()[0], 1)
            self.assertEqual(conn.execute('SELECT count(*) FROM email_outbox').fetchone()[0], 1)

    def test_welcome_atomic_retry_and_replay(self):
        with patch('db.generate_reset_code', return_value='123456'):
            result = registration.start_registration('new@example.com')
        outbox.process_one()
        registration.verify_registration(result.challenge_id, '123456', 'New', 'new-password')
        uid = db.get_password_reset_user_id('new@example.com')
        self.send.return_value = False
        outbox.process_one()
        first = self.send.call_args
        registration.verify_registration(result.challenge_id, '123456', 'Other', 'other-password')
        self.due()
        self.send.return_value = True
        outbox.process_one()
        self.assertEqual(first, self.send.call_args)
        self.assertEqual(first.kwargs['idempotency_key'], f'welcome/{uid}')
        self.assertFalse(outbox.process_one())
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM email_outbox WHERE kind='welcome'").fetchone()[0], 1)
        self.assertIsNotNone(db.authenticate('new@example.com', 'new-password'))

    def test_welcome_queue_failure_rolls_back_user_creation(self):
        with patch('db.generate_reset_code', return_value='123456'):
            result = registration.start_registration('new@example.com')
        with closing(db.get_connection()) as conn, conn:
            conn.execute("""CREATE TRIGGER fail_welcome BEFORE INSERT ON email_outbox
                WHEN NEW.kind='welcome' BEGIN SELECT RAISE(ABORT, 'test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            registration.verify_registration(result.challenge_id, '123456', 'New', 'new-password')
        self.assertFalse(db.email_exists('new@example.com'))
        self.assertEqual(db.get_registration_challenge(result.challenge_id)['state'], 'pending')

    def test_streamlit_reset_invalidates_unresolved_queued_reset(self):
        result = reset.start_password_reset('user@example.com')
        self.assertIsNone(db.get_password_reset_challenge(result.challenge_id)['user_id'])
        code = db.create_password_reset_code('user@example.com')
        self.assertTrue(db.reset_password_with_email_code('user@example.com', code, 'new-password')[0])
        outbox.process_one()
        self.send.assert_not_called()
        self.assertEqual(self.job(result.challenge_id)['state'], 'cancelled')

    def test_queue_cipher_key_rotation_fails_without_secret_logs(self):
        result = reset.start_password_reset('user@example.com')
        with patch.dict(os.environ, {'RESEND_API_KEY': 'different-private-key'}), self.assertLogs('email_outbox') as logs:
            outbox.process_one()
        self.send.assert_not_called()
        self.assertEqual(self.job(result.challenge_id)['state'], 'pending')
        self.assertNotIn('different-private-key', str(logs.output))
        self.due()
        outbox.process_one()
        self.assertEqual(self.job(result.challenge_id)['state'], 'sent')

    def test_real_worker_survives_transient_database_error_and_stops(self):
        delivered = Event()
        result = reset.start_password_reset('user@example.com')
        def send(*args, **kwargs):
            delivered.set()
            return True
        self.send.side_effect = send
        original = outbox.process_one
        calls = 0
        def transient():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise sqlite3.OperationalError('PRIVATE_DB_DETAILS')
            return original()
        worker = outbox.MailWorker()
        with patch.object(outbox, 'process_one', side_effect=transient), self.assertLogs('email_outbox') as logs:
            # Use the real thread despite the fixture disabling lifespan startup.
            worker.thread.start()
            try:
                self.assertTrue(delivered.wait(4))
            finally:
                worker.stop()
        self.assertFalse(worker.thread.is_alive())
        self.assertEqual(self.job(result.challenge_id)['state'], 'sent')
        self.assertNotIn('PRIVATE_DB_DETAILS', str(logs.output))


class RegistrationEnumerationLimits(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, 'DB_PATH', str(Path(folder) / 'test.db')))
        self.enterContext(patch.object(outbox.MailWorker, 'start'))
        self.client = self.enterContext(TestClient(app))

    def test_existing_addresses_generic_start_and_headers_cannot_bypass(self):
        with closing(db.get_connection()) as conn, conn:
            for i in range(11):
                conn.execute('INSERT INTO users(username,email,name,password_hash) VALUES (?,?,?,?)',
                             (f'user{i}@example.com', f'user{i}@example.com', 'User', 'unused'))
        for i in range(5):
            response = self.client.post('/auth/register/start', json={'email': f'user{i}@example.com'},
                                        headers={'X-Forwarded-For': f'192.0.2.{i}', 'CF-Connecting-IP': f'192.0.2.{i}'})
            self.assertEqual(response.status_code, 200)
        db.init_db()
        with patch.object(db, 'email_exists', side_effect=AssertionError('must not query users')):
            response = self.client.post('/auth/register/start', json={'email': 'user10@example.com'})
        self.assertEqual(response.status_code, 429)

    def test_global_limit_bounds_distributed_sources(self):
        for i in range(100):
            request = Request({'type': 'http', 'client': (f'198.51.100.{i}', 1), 'headers': []})
            limit_registration_source(request)
        db.init_db()
        with self.assertRaises(HTTPException) as caught:
            limit_registration_source(Request({'type': 'http', 'client': ('203.0.113.1', 1), 'headers': []}))
        self.assertEqual(caught.exception.status_code, 429)

    def test_ipv6_subnet_and_concurrent_attempts_share_quota(self):
        def attempt(i):
            request = Request({'type': 'http', 'client': (f'2001:db8:abcd:1::{i:x}', 1), 'headers': []})
            try:
                limit_registration_source(request)
                return True
            except HTTPException:
                return False
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(attempt, range(20))), 10)
