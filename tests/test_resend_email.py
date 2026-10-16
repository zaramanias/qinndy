import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch, MagicMock

from fastapi.testclient import TestClient
import api_registration_service as registration
import api_password_reset_service as reset
from api_app import app
from api_auth import issue_api_token, resolve_api_token
import db
import email_outbox
import email_links
import resend_mailer
from email_templates import render_email


class ResendFlowTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("email_outbox.MailWorker.start"))
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, 'DB_PATH', str(Path(folder) / 'test.db')))
        self.enterContext(patch.dict(os.environ, {
            'QINNDY_MAIL_QUEUE_KEY': '', 'RESEND_API_KEY': 'test-key', 'QINNDY_PUBLIC_API_ORIGIN': 'https://api.example.com',
            'QINNDY_EMAIL_LANGUAGE': 'en'}))
        self.send = self.enterContext(patch('resend_mailer.send_email', return_value=True))
        self.client = self.enterContext(TestClient(app))

    def start_registration(self):
        result = registration.start_registration('new@example.com')
        email_outbox.process_one()
        body = self.send.call_args.args[1]['html']
        token = body.split('/auth/email/registration#')[1].split(chr(34))[0]
        return result, token

    def complete(self, token, kind='registration'):
        response = self.client.post('/auth/email/' + kind,
                                json={'token': token, 'name': 'Alice', 'password': 'new-password'})
        email_outbox.process_one()
        return response

    def test_link_hashed_get_safe_post_creates_once(self):
        result, token = self.start_registration()
        with closing(db.get_connection()) as conn:
            row = dict(conn.execute('SELECT * FROM email_links').fetchone())
        self.assertNotIn(token, str(row))
        self.assertEqual(row['token_hash'], email_links.digest(token))
        self.assertLessEqual(row['expires_at'], time.time() + 900)
        page = self.client.get('/auth/email/registration')
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers['referrer-policy'], 'no-referrer')
        self.assertIn('history.replaceState', page.text)
        self.assertIsNone(db.get_password_reset_user_id('new@example.com'))
        self.assertEqual(self.complete(token).status_code, 200)
        self.assertEqual(self.send.call_count, 2)
        self.assertIn('ready', self.send.call_args.args[1]['subject'])
        self.assertEqual(self.complete(token).status_code, 200)
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(db.get_registration_challenge(result.challenge_id)['state'], 'used')

    def test_code_compatibility_also_sends_welcome(self):
        with patch('db.generate_reset_code', return_value='123456'):
            result, _ = self.start_registration()
        registration.verify_registration(result.challenge_id, '123456', 'Alice', 'password')
        email_outbox.process_one()
        self.assertEqual(self.send.call_count, 2)

    def test_expiry_wrong_token_and_wrong_purpose(self):
        _, token = self.start_registration()
        self.assertEqual(self.complete('x' * 43).status_code, 400)
        self.assertEqual(self.complete(token, 'reset').status_code, 400)
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE email_links SET expires_at=0')
        self.assertEqual(self.complete(token).status_code, 400)
        self.assertEqual(self.send.call_count, 1)

    def test_resend_invalidates_old_link(self):
        _, old = self.start_registration()
        with patch('db.time.time', return_value=time.time() + 61):
            _, new = self.start_registration()
        self.assertEqual(self.complete(old).status_code, 400)
        self.assertEqual(self.complete(new).status_code, 200)

    def test_concurrent_welcome_claim(self):
        _, token = self.start_registration()
        self.complete(token)
        uid = db.get_password_reset_user_id('new@example.com')
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE welcome_deliveries SET claimed=0')
            conn.execute("DELETE FROM email_outbox WHERE kind='welcome'")
        self.send.reset_mock()
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(email_links.send_welcome, [uid] * 4))
        email_outbox.process_one()
        self.assertEqual(self.send.call_count, 1)

    def test_welcome_failure_does_not_repeat_or_undo_registration(self):
        _, token = self.start_registration()
        self.send.return_value = False
        self.assertEqual(self.complete(token).status_code, 200)
        self.assertEqual(self.complete(token).status_code, 200)
        self.assertEqual(self.send.call_count, 2)
        self.assertIsNotNone(db.authenticate('new@example.com', 'new-password'))

    def test_reset_link_revokes_both_sessions_and_all_tokens(self):
        db.register_user('User', 'old-password', 'user@example.com')
        uid = db.get_password_reset_user_id('user@example.com')
        api = issue_api_token(uid)['access_token']
        streamlit = db.create_user_session(uid, 'fp')
        db.create_password_reset_code('user@example.com')
        reset.start_password_reset('user@example.com')
        email_outbox.process_one()
        token = self.send.call_args.args[1]['html'].split('/auth/email/reset#')[1].split(chr(34))[0]
        self.assertEqual(self.complete(token, 'reset').status_code, 200)
        self.assertIsNone(resolve_api_token(api))
        self.assertIsNone(db.validate_session(streamlit, 'fp'))
        self.assertIsNone(db.authenticate('user@example.com', 'old-password'))
        self.assertIsNotNone(db.authenticate('user@example.com', 'new-password'))
        self.assertEqual(self.complete(token, 'reset').status_code, 400)
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM password_reset_codes').fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT count(*) FROM email_links WHERE kind='reset'").fetchone()[0], 0)

    def reset_fixture(self):
        db.register_user('User', 'old-password', 'user@example.com')
        with patch('db.generate_reset_code', return_value='012345'):
            challenge = reset.start_password_reset('user@example.com')
        email_outbox.process_one()
        token = self.send.call_args.args[1]['html'].split('/auth/email/reset#')[1].split(chr(34))[0]
        return challenge.challenge_id, token

    def reset_post(self, token, password='first-password', client=None):
        return (client or self.client).post('/auth/email/reset',
            json={'token': token, 'password': password})

    def code_post(self, challenge, password='second-password'):
        return self.client.post('/auth/password-reset/verify', json={
            'challenge_id': challenge, 'code': '012345', 'new_password': password})

    def test_reset_reopen_and_other_browser_cannot_reuse_link_or_code(self):
        challenge, token = self.reset_fixture()
        self.assertEqual(self.reset_post(token).status_code, 200)
        uid = db.get_password_reset_user_id('user@example.com')
        new_session = issue_api_token(uid)['access_token']
        # GET has no token: a page opening is not evidence of password mutation.
        page = self.client.get('/auth/email/reset')
        self.assertEqual(page.status_code, 200)
        self.assertIn('Ссылка уже использована или срок её действия истёк. Запросите новую', page.text)
        with TestClient(app) as another_browser:
            self.assertEqual(self.reset_post(token, 'different-password', another_browser).status_code, 400)
        self.assertEqual(self.code_post(challenge).status_code, 400)
        self.assertIsNotNone(db.authenticate('user@example.com', 'first-password'))
        self.assertIsNone(db.authenticate('user@example.com', 'different-password'))
        self.assertEqual(resolve_api_token(new_session), uid)
        self.assertIsNone(email_links.resolve_link('reset', token))

    def test_reset_code_consumes_link_and_resend_never_revives_old_credentials(self):
        challenge, token = self.reset_fixture()
        self.assertEqual(self.code_post(challenge).status_code, 200)
        self.assertEqual(self.reset_post(token).status_code, 400)
        later = reset.start_password_reset('user@example.com')
        email_outbox.process_one()
        self.assertNotEqual(later.challenge_id, challenge)
        self.assertEqual(self.reset_post(token).status_code, 400)
        self.assertEqual(self.code_post(challenge).status_code, 400)
        current = self.send.call_args.args[1]['html'].split('/auth/email/reset#')[1].split(chr(34))[0]
        self.assertEqual(self.reset_post(current).status_code, 200)

    def test_pending_reset_resend_invalidates_old_link_and_code(self):
        challenge, token = self.reset_fixture()
        later = reset.start_password_reset('user@example.com')
        email_outbox.process_one()
        self.assertNotEqual(later.challenge_id, challenge)
        self.assertEqual(self.reset_post(token).status_code, 400)
        self.assertEqual(self.code_post(challenge).status_code, 400)
        self.assertIsNone(email_links.resolve_link('reset', token))
        self.assertIsNotNone(db.authenticate('user@example.com', 'old-password'))

    def test_parallel_link_and_code_or_link_only_one_commit(self):
        from threading import Barrier
        challenge, token = self.reset_fixture()
        # Force both requests past prechecks before either enters the write transaction.
        original = db.complete_password_reset_with_challenge
        for competing_code in (False, True):
            if competing_code:
                with patch('db.generate_reset_code', return_value='012345'):
                    challenge = reset.start_password_reset('user@example.com').challenge_id
                email_outbox.process_one()
                token = self.send.call_args.args[1]['html'].split('/auth/email/reset#')[1].split(chr(34))[0]
            barrier = Barrier(2)
            def complete(*args, **kwargs):
                barrier.wait(timeout=10)
                return original(*args, **kwargs)
            with patch.object(db, 'complete_password_reset_with_challenge', side_effect=complete):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    first = pool.submit(self.reset_post, token, 'first-password')
                    second = (pool.submit(self.code_post, challenge, 'second-password') if competing_code
                              else pool.submit(self.reset_post, token, 'second-password'))
                    responses = [first.result(), second.result()]
            self.assertEqual(sorted(r.status_code for r in responses), [200, 400])
            winner = 'first-password' if responses[0].status_code == 200 else 'second-password'
            loser = 'second-password' if responses[0].status_code == 200 else 'first-password'
            self.assertIsNotNone(db.authenticate('user@example.com', winner))
            self.assertIsNone(db.authenticate('user@example.com', loser))
            self.assertEqual(self.reset_post(token).status_code, 400)

    def test_reset_rollback_preserves_link_password_and_sessions(self):
        import sqlite3
        _, token = self.reset_fixture()
        uid = db.get_password_reset_user_id('user@example.com')
        session = issue_api_token(uid)['access_token']
        with closing(db.get_connection()) as conn, conn:
            conn.execute("CREATE TRIGGER fail_consumption BEFORE UPDATE OF state ON password_reset_challenges WHEN NEW.state='used' BEGIN SELECT RAISE(ABORT, 'test'); END")
        response = self.reset_post(token)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "Authentication temporarily unavailable"})
        self.assertEqual(response.headers["retry-after"], "5")
        self.assertIsNotNone(email_links.resolve_link('reset', token))
        self.assertIsNotNone(db.authenticate('user@example.com', 'old-password'))
        self.assertEqual(resolve_api_token(session), uid)

    def test_link_expiry_rechecked_inside_commit(self):
        _, token = self.reset_fixture()
        original = db.complete_password_reset_with_challenge
        def expire_before_commit(*args, **kwargs):
            with closing(db.get_connection()) as conn, conn:
                conn.execute("UPDATE email_links SET expires_at=0 WHERE kind='reset'")
            return original(*args, **kwargs)
        with patch.object(db, 'complete_password_reset_with_challenge', side_effect=expire_before_commit):
            self.assertEqual(self.reset_post(token).status_code, 400)
        self.assertIsNotNone(db.authenticate('user@example.com', 'old-password'))

    def test_streamlit_reset_revokes_api_and_link(self):
        db.register_user('User', 'old-password', 'user@example.com')
        uid = db.get_password_reset_user_id('user@example.com')
        api = issue_api_token(uid)['access_token']
        reset.start_password_reset('user@example.com')
        code = db.create_password_reset_code('user@example.com')
        self.assertTrue(db.reset_password_with_email_code('user@example.com', code, 'new-password')[0])
        self.assertIsNone(resolve_api_token(api))
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM email_links').fetchone()[0], 0)

    def test_public_reset_contract_and_delivery_failure(self):
        db.register_user('User', 'old-password', 'user@example.com')
        self.send.return_value = False
        responses = [self.client.post('/auth/password-reset/start', json={'email': email})
                     for email in ('user@example.com', 'missing@example.com')]
        self.assertEqual([r.status_code for r in responses], [200, 200])
        self.assertEqual(set(responses[0].json()), set(responses[1].json()))
        self.assertEqual(responses[0].json()['expires_in'], responses[1].json()['expires_in'])
        for _ in range(2):
            reset.start_password_reset('missing@example.com')
        with self.assertRaises(reset.PasswordResetRateLimitError):
            reset.start_password_reset('missing@example.com')

    def test_no_secrets_in_validation_response(self):
        response = self.client.post('/auth/email/reset', json={'token': 'private-token', 'password': []})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn('private-token', response.text)

    def test_missing_https_origin_fails_closed(self):
        for origin in ('', 'http://example.com', 'https://localhost', 'https://127.0.0.1',
                       'https://example.com/path', 'https://user:pass@example.com', 'https://10.0.0.1'):
            with self.subTest(origin=origin), patch.dict(os.environ, {'QINNDY_PUBLIC_API_ORIGIN': origin}):
                with self.assertRaises(ValueError):
                    email_links.public_origin()
        with patch.dict(os.environ, {'QINNDY_PUBLIC_API_ORIGIN': ''}):
            with self.assertRaises(registration.RegistrationDeliveryError):
                self.start_registration()
        self.send.assert_not_called()

    def test_migration_preserves_users(self):
        db.register_user('User', 'old-password', 'user@example.com')
        with closing(db.get_connection()) as conn, conn:
            before = tuple(conn.execute('SELECT * FROM users').fetchone())
            conn.execute('DROP TABLE email_links')
            conn.execute('DROP TABLE welcome_deliveries')
        db.init_db()
        db.init_db()
        with closing(db.get_connection()) as conn:
            self.assertEqual(tuple(conn.execute('SELECT * FROM users').fetchone()), before)


class EmailContentAndTransportTests(unittest.TestCase):
    @patch.dict(os.environ, {'QINNDY_EMAIL_LOGO_LIGHT_URL': '', 'QINNDY_EMAIL_LOGO_DARK_URL': ''})
    def test_templates_and_locale_fallback(self):
        for language in ('en', 'ru', 'es', 'unknown'):
            for kind in ('registration', 'reset', 'welcome'):
                message = render_email(kind, language=language,
                                       url='https://example.com/#safe' if kind != 'welcome' else None)
                self.assertTrue(message['text'])
                for value in ('#F4F8F2', '#327A53', 'qinndy'):
                    self.assertIn(value, message['html'])
                self.assertNotIn('<img', message['html'])
        self.assertIn('Подтвердить', render_email('registration', language='ru', url='https://example.com')['html'])
        self.assertIn('&lt;', render_email('reset', code='<script>')['html'])

    def test_streamlit_code_delivery_preserves_language(self):
        import mailer
        with patch('mailer._use_resend', return_value=True), patch('resend_mailer.send_email', return_value=True) as send:
            self.assertTrue(mailer.send_registration_email('user@example.com', '123456', language='es')[0])
            self.assertIn('bienvenida', send.call_args.args[1]['subject'])
            self.assertIn('123456', send.call_args.args[1]['text'])
            self.assertNotIn('class="button"', send.call_args.args[1]['html'])
            self.assertNotIn('/auth/email/', send.call_args.args[1]['html'])

    def test_transactional_payload_has_no_unsupported_tracking_controls(self):
        # This checks our request, not the live domain's tracking configuration.
        response = MagicMock()
        response.__enter__.return_value.status = 200
        with patch.dict(os.environ, {'RESEND_API_KEY': 'test-key'}), \
                patch('resend_mailer.urlopen', return_value=response) as send:
            for kind in ('registration', 'reset', 'welcome'):
                with self.subTest(kind=kind):
                    message = render_email(kind, language='en', **(
                        {} if kind == 'welcome' else {
                            'url': 'https://api.example.com/auth/email/' + kind + '#test-token',
                            'code': '123456'}))
                    self.assertTrue(resend_mailer.send_email('user@example.com', message))
                    request = send.call_args.args[0]
                    payload = json.loads(request.data)
                    self.assertEqual(set(payload), {'from', 'to', 'reply_to', 'subject', 'html', 'text'})
                    for field in ('subject', 'html', 'text'):
                        self.assertEqual(payload[field], message[field])
                    self.assertEqual(request.full_url, 'https://api.resend.com/emails')
                    self.assertFalse(any('track' in name.lower() for name, _ in request.header_items()))
            self.assertEqual(send.call_count, 3)

    def test_rest_contract_and_safe_failure(self):
        message = render_email('welcome')
        response = MagicMock()
        response.__enter__.return_value.status = 200
        with patch.dict(os.environ, {'RESEND_API_KEY': 'private-key', 'RESEND_FROM_EMAIL': 'support@qinndy.com'}), patch('resend_mailer.urlopen', return_value=response) as call:
            self.assertTrue(resend_mailer.send_email('user@example.com', message, idempotency_key='welcome/1'))
            request = call.call_args.args[0]
            self.assertEqual(request.full_url, 'https://api.resend.com/emails')
            self.assertEqual(request.get_header('User-agent'), 'qinndy/1.0')
            self.assertEqual(request.get_method(), 'POST')
            body = json.loads(request.data)
            self.assertEqual(body['from'], 'qinndy <support@qinndy.com>')
            self.assertEqual(body['reply_to'], 'support@qinndy.com')
            self.assertEqual(body['text'], message['text'])
            self.assertEqual(request.get_header('Idempotency-key'), 'welcome/1')
        with patch('resend_mailer.urlopen', side_effect=OSError('private-key')):
            with self.assertLogs('resend_mailer', level='WARNING') as logs:
                self.assertFalse(resend_mailer.send_email('user@example.com', message))
            self.assertEqual(logs.output, [
                'WARNING:resend_mailer:Resend delivery failed: category=network_error http_status=unavailable'])

    def test_safe_error_categories_never_log_sensitive_data(self):
        from urllib.error import HTTPError, URLError
        secret = 'private-key recipient@example.com private-token code-123456 private-body'
        body = MagicMock()
        failures = [
            (HTTPError('https://example.com/' + secret, 403, secret, {'Secret': secret}, body),
             'provider_rejected', '403'),
            (HTTPError('https://example.com', 429, secret, {}, body), 'provider_rejected', '429'),
            (TimeoutError(secret), 'timeout', 'unavailable'),
            (URLError(TimeoutError(secret)), 'timeout', 'unavailable'),
            (URLError(secret), 'network_error', 'unavailable'),
            (OSError(secret), 'network_error', 'unavailable'),
            (ValueError(secret), 'unexpected_error', 'unavailable'),
        ]
        for error, category, status in failures:
            with self.subTest(category=category, status=status), \
                    patch.dict(os.environ, {'RESEND_API_KEY': secret}), \
                    patch('resend_mailer.urlopen', side_effect=error), \
                    self.assertLogs('resend_mailer', level='WARNING') as logs:
                self.assertFalse(resend_mailer.send_email('recipient@example.com',
                    {'subject': secret, 'html': secret, 'text': secret}, idempotency_key=secret))
            self.assertEqual(logs.output, [
                f'WARNING:resend_mailer:Resend delivery failed: category={category} http_status={status}'])
            self.assertTrue(all(record.exc_info is None for record in logs.records))
        body.read.assert_not_called()

    def test_non_success_response_and_success_logging(self):
        response = MagicMock()
        with patch('resend_mailer.urlopen', return_value=response):
            response.__enter__.return_value.status = 503
            with self.assertLogs('resend_mailer', level='WARNING') as logs:
                self.assertFalse(resend_mailer.send_email('recipient@example.com', render_email('welcome')))
            self.assertEqual(logs.output, [
                'WARNING:resend_mailer:Resend delivery failed: category=provider_rejected http_status=503'])
            response.__enter__.return_value.status = 200
            with self.assertNoLogs('resend_mailer'):
                self.assertTrue(resend_mailer.send_email('recipient@example.com', render_email('welcome')))
