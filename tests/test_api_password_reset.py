import tempfile
import os
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import db
import email_outbox
import api_password_reset_service as service
from api_app import app
from api_auth import issue_api_token, resolve_api_token


class ApiPasswordResetTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"QINNDY_MAIL_QUEUE_KEY": "", "RESEND_API_KEY": "test-key", "QINNDY_PUBLIC_API_ORIGIN": "https://api.qinndy.com"}))
        self.enterContext(patch("email_outbox.MailWorker.start"))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        db.register_user('User', 'old-password', 'user@example.com')
        self.uid = db.get_password_reset_user_id('user@example.com')
        patcher = patch('resend_mailer.send_email', return_value=True)
        self.mail = patcher.start()
        self.addCleanup(patcher.stop)
        self.client = self.enterContext(TestClient(app))

    def start(self, email='user@example.com'):
        with patch('db.generate_reset_code', return_value='012345'):
            response = self.client.post('/auth/password-reset/start', json={'email': email})
        email_outbox.process_one()
        return response

    def body(self, cid):
        return {'challenge_id': cid, 'code': '012345', 'new_password': 'new-password'}

    def test_start_safe_contract(self):
        existing = self.start()
        self.mail.reset_mock()
        unknown = self.start('unknown@example.com')
        self.mail.assert_not_called()
        self.mail.return_value = False
        with patch("db.time.time", return_value=__import__("time").time() + 61):
            failed = self.start()
        for response in (existing, unknown, failed):
            self.assertEqual(response.status_code, 200)
            self.assertEqual(set(response.json()), {'challenge_id', 'expires_in'})
            self.assertEqual(response.json()['expires_in'], 900)
        self.assertEqual(db.get_password_reset_challenge(failed.json()['challenge_id'])['state'], 'pending')

    def test_start_validation_rate(self):
        self.assertEqual(self.start('invalid').status_code, 422)
        now=__import__('time').time()
        for i in range(3):
            with patch('db.time.time', return_value=now+i*61):
                self.assertEqual(self.start().status_code, 200)
        with patch('db.time.time', return_value=now+183):
            self.assertEqual(self.start().status_code, 429)

    def test_reset_login_revocation_and_replay(self):
        old_token = issue_api_token(self.uid)['access_token']
        streamlit = db.create_user_session(self.uid, 'fp')
        body = self.body(self.start().json()['challenge_id'])
        response = self.client.post('/auth/password-reset/verify', json=body)
        self.assertEqual((response.status_code, response.json()), (200, {'status': 'ok'}))
        self.assertEqual(self.client.get('/auth/me', headers={'Authorization': 'Bearer ' + old_token}).status_code, 401)
        self.assertIsNone(db.validate_session(streamlit, 'fp'))
        self.assertEqual(self.client.post('/auth/login', json={'email': 'user@example.com', 'password': 'old-password'}).status_code, 401)
        login = self.client.post('/auth/login', json={'email': 'user@example.com', 'password': 'new-password'})
        self.assertEqual(login.status_code, 200)
        new_token = login.json()['access_token']
        replay = self.client.post('/auth/password-reset/verify', json=body)
        self.assertEqual(replay.status_code, 400)
        self.assertEqual(resolve_api_token(new_token), self.uid)

    def test_wrong_and_unavailable(self):
        body = self.body(self.start().json()['challenge_id'])
        wrong = self.client.post('/auth/password-reset/verify', json=dict(body, code='999999'))
        self.assertEqual((wrong.status_code, wrong.json()), (400, {'detail': 'Password reset challenge is invalid or expired'}))
        expected = {'detail': 'Password reset challenge is invalid or expired'}
        unknown = self.client.post('/auth/password-reset/verify', json=dict(body, challenge_id='unknown'))
        self.assertEqual((unknown.status_code, unknown.json()), (400, expected))
        for clause in ("expires_at='2000-01-01T00:00:00+00:00'", "state='delivery_failed'", 'attempts=5'):
            with closing(db.get_connection()) as conn, conn:
                conn.execute("UPDATE password_reset_challenges SET state='pending', attempts=0, expires_at='2999-01-01T00:00:00+00:00'")
                conn.execute('UPDATE password_reset_challenges SET ' + clause)
            response = self.client.post('/auth/password-reset/verify', json=body)
            self.assertEqual((response.status_code, response.json()), (400, expected))

    def test_invalid_password_and_verify_rate(self):
        body = self.body(self.start().json()['challenge_id'])
        self.assertEqual(self.client.post('/auth/password-reset/verify', json=dict(body, new_password='short')).status_code, 422)
        for _ in range(5):
            db.allow_auth_attempt('reset_verify', 'user@example.com', 5, 900)
        self.assertEqual(self.client.post('/auth/password-reset/verify', json=body).status_code, 429)

    def test_extra_and_invalid_types_no_secrets(self):
        for endpoint, body in (('start', {'email': 'user@example.com'}), ('verify', self.body('opaque'))):
            for field in ('user_id', 'password_hash', 'code_hash', 'extra', 'email'):
                if field in body:
                    continue
                response = self.client.post('/auth/password-reset/' + endpoint, json=dict(body, **{field: 'private-secret'}))
                self.assertEqual((response.status_code, response.json()), (422, {'detail': 'Invalid password reset fields'}))
        response = self.client.post('/auth/password-reset/verify', json=dict(self.body('opaque'), new_password=['private-secret']))
        self.assertEqual(response.json(), {'detail': 'Invalid password reset fields'})

    def test_service_boundary_and_safe_errors(self):
        for endpoint, body, method, result in (
            ('start', {'email': 'user@example.com'}, 'start_password_reset', service.PasswordResetStartResult('opaque', 900)),
            ('verify', self.body('opaque'), 'verify_password_reset', service.PasswordResetVerifyResult()),
        ):
            with patch.object(service, method, return_value=result) as call:
                self.assertEqual(self.client.post('/auth/password-reset/' + endpoint, json=body).status_code, 200)
                call.assert_called_once_with(*body.values())
            for error, status in ((service.PasswordResetValidationError, 422), (service.PasswordResetRateLimitError, 429), (RuntimeError, 500)):
                # This test isolates service error mapping; quota behavior has dedicated tests.
                with closing(db.get_connection()) as conn, conn:
                    conn.execute('DELETE FROM auth_attempts')
                with patch.object(service, method, side_effect=error('private-password/hash')):
                    response = self.client.post('/auth/password-reset/' + endpoint, json=body)
                self.assertEqual(response.status_code, status)
                self.assertNotIn('private', response.text)
                if status == 500:
                    self.assertEqual(response.json(), {'detail': 'Password reset could not be completed'})

    def test_health_public(self):
        self.assertEqual(self.client.get('/health').json(), {'status': 'ok'})
