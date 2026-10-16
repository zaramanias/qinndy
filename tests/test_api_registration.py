import tempfile
import os
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import db
import email_outbox
import api_registration_service as service
from api_app import app
from api_auth import resolve_api_token


class ApiRegistrationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"QINNDY_MAIL_QUEUE_KEY": "", "RESEND_API_KEY": "test-key", "QINNDY_PUBLIC_API_ORIGIN": "https://api.qinndy.com"}))
        self.enterContext(patch("email_outbox.MailWorker.start"))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        patcher = patch('mailer.send_registration_email', return_value=(True, 'sent'))
        self.mailer = patcher.start()
        self.addCleanup(patcher.stop)
        self.client = self.enterContext(TestClient(app))

    def start(self, email='alice@example.com'):
        return self.client.post('/auth/register/start', json={'email': email})

    def body(self, challenge_id):
        return dict(challenge_id=challenge_id, code='012345', name='Alice', password='secret')

    def prepare(self):
        with patch('db.generate_reset_code', return_value='012345'):
            response = self.start()
        self.assertEqual(response.status_code, 200)
        return response.json()['challenge_id']

    def test_start_public_contract_and_forwarding(self):
        result = service.RegistrationStartResult('opaque', 900, 60)
        with patch.object(service, 'start_registration', return_value=result) as start:
            response = self.start(' Alice@Example.com ')
        start.assert_called_once_with(' Alice@Example.com ')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'challenge_id': 'opaque', 'expires_in': 900, 'resend_after': 60})

    def test_start_error_mapping(self):
        for error, status, detail in (
            (service.RegistrationValidationError, 422, 'Invalid registration fields'),
                        (service.RegistrationRateLimitError, 429, 'Too many registration attempts'),
            (service.RegistrationDeliveryError, 503, 'Verification email could not be sent'),
            (RuntimeError, 500, 'Registration could not be completed'),
        ):
            with self.subTest(error=error), patch.object(service, 'start_registration', side_effect=error('private-secret')):
                response = self.start()
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json(), {'detail': detail})
        with patch.object(service, 'start_registration', side_effect=service.RegistrationEmailExistsError):
            response = self.start('legacy@example.com')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(set(response.json()), {'challenge_id', 'expires_in', 'resend_after'})

    def test_start_real_validation_rate_and_delivery(self):
        self.assertEqual(self.start('invalid').status_code, 422)
        self.prepare()
        self.assertEqual(self.start().status_code, 429)
        self.mailer.return_value = (False, 'private SMTP details')
        response = self.start('other@example.com')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['expires_in'], 900)

    def test_verify_creates_user_replays_and_login(self):
        body = self.body(self.prepare())
        for _ in range(2):
            response = self.client.post('/auth/register/verify', json=body)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'status': 'ok'})
        with closing(db.get_connection()) as conn:
            users = conn.execute('SELECT * FROM users').fetchall()
            self.assertEqual(len(users), 1)
            self.assertEqual(users[0]['email'], 'alice@example.com')
            self.assertEqual(conn.execute('SELECT count(*) FROM api_sessions').fetchone()[0], 0)
        login = self.client.post('/auth/login', json={'email': 'alice@example.com', 'password': 'secret'})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(resolve_api_token(login.json()['access_token']), users[0]['id'])
        # Address quota applies equally; existing account start is generic after cooldown.
        self.assertEqual(self.start().status_code, 429)
        with patch('db.time.time', return_value=__import__('time').time() + 61):
            self.assertEqual(self.start().status_code, 200)

    def test_verify_forwarding_and_typed_errors(self):
        body = self.body('opaque')
        with patch.object(service, 'verify_registration', return_value=service.RegistrationVerifyResult()) as verify:
            self.assertEqual(self.client.post('/auth/register/verify', json=body).json(), {'status': 'ok'})
        verify.assert_called_once_with('opaque', '012345', 'Alice', 'secret')
        for error, status, detail in (
            (service.RegistrationValidationError, 422, 'Invalid registration fields'),
            (service.RegistrationChallengeError, 400, 'Registration challenge is invalid or expired'),
            (service.RegistrationCodeError, 400, 'Invalid verification code'),
            (service.RegistrationEmailExistsError, 409, 'Email already registered'),
            (RuntimeError, 500, 'Registration could not be completed'),
        ):
            with self.subTest(error=error), patch.object(service, 'verify_registration', side_effect=error('private-secret')):
                response = self.client.post('/auth/register/verify', json=body)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json(), {'detail': detail})

    def test_wrong_and_unavailable_challenges(self):
        body = self.body(self.prepare())
        wrong = dict(body, code='999999')
        response = self.client.post('/auth/register/verify', json=wrong)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'detail': 'Invalid verification code'})
        response = self.client.post('/auth/register/verify', json=dict(body, challenge_id='unknown'))
        expected = {'detail': 'Registration challenge is invalid or expired'}
        self.assertEqual((response.status_code, response.json()), (400, expected))
        for assignment in ("expires_at='2000-01-01T00:00:00+00:00'", "state='delivery_failed'", 'attempts=5'):
            with closing(db.get_connection()) as conn, conn:
                conn.execute("UPDATE registration_challenges SET state='pending', attempts=0, expires_at='2999-01-01T00:00:00+00:00'")
                conn.execute('UPDATE registration_challenges SET ' + assignment)
            response = self.client.post('/auth/register/verify', json=body)
            self.assertEqual((response.status_code, response.json()), (400, expected))

    def test_invalid_fields_and_no_secret_echo(self):
        body = self.body(self.prepare())
        for changes in ({'name': ' '}, {'password': 'short'}, {'password': 'я'*37},
                        {'code': 'bad'}, {'code': ''}, {'password': ['private-password']},
                        {'code': 123456}):
            response = self.client.post('/auth/register/verify', json=dict(body, **changes))
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json(), {'detail': 'Invalid registration fields'})

    def test_extra_fields_forbidden(self):
        for endpoint, body, function in (
            ('start', {'email': 'alice@example.com'}, 'start_registration'),
            ('verify', self.body('opaque'), 'verify_registration'),
        ):
            for extra in ('email', 'user_id', 'prediction', 'code_hash', 'password_hash', 'extra'):
                if extra in body:
                    continue
                with patch.object(service, function) as boundary:
                    response = self.client.post('/auth/register/' + endpoint, json=dict(body, **{extra: 'private-secret'}))
                boundary.assert_not_called()
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json(), {'detail': 'Invalid registration fields'})

    def test_health_public(self):
        response = self.client.get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})
