import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from contextlib import closing

from fastapi.testclient import TestClient
import db
import api_auth
from api_app import app
from tests import test_api_password_reset_service as reset_tests


class LoginResetRaceTests(unittest.TestCase):
    setUp = reset_tests.PasswordResetVerifyTests.setUp

    def reset(self):
        import api_password_reset_service
        return api_password_reset_service.verify_password_reset('one', '012345', 'new-password')

    def credentials(self):
        return db.authenticate_api_email_credentials('user@example.com', 'old-password')

    def test_reset_before_api_issuance_returns_normal_401(self):
        original = api_auth.issue_api_token_for_login
        def issue(uid, expected):
            self.reset()
            return original(uid, expected)
        with TestClient(app) as client, patch.object(api_auth, 'issue_api_token_for_login', side_effect=issue):
            response = client.post('/auth/login', json={'email': 'user@example.com', 'password': 'old-password'})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {'detail': 'Invalid email or password'})
        self.assertEqual(response.headers['www-authenticate'], 'Bearer')
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM api_sessions').fetchone()[0], 0)

    def test_reset_before_streamlit_issuance(self):
        user = db.authenticate('user@example.com', 'old-password')
        self.reset()
        self.assertIsNone(db.create_user_session_if_password_unchanged(user['id'], user['password_hash'], 'fp'))
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM user_sessions').fetchone()[0], 0)

    def test_normal_issuance_then_reset_and_replay(self):
        user = self.credentials()
        api = api_auth.issue_api_token_for_login(user['id'], user['password_hash'])['access_token']
        streamlit = db.create_user_session_if_password_unchanged(user['id'], user['password_hash'], 'fp')
        self.assertEqual(api_auth.resolve_api_token(api), user['id'])
        self.assertIsNotNone(db.validate_session(streamlit, 'fp'))
        with closing(db.get_connection()) as conn:
            hashes = [row['token_hash'] for row in conn.execute('SELECT token_hash FROM api_sessions')]
        self.assertNotIn(api, hashes)
        self.assertIn(api_auth.hash_api_token(api), hashes)
        self.reset()
        self.assertIsNone(api_auth.resolve_api_token(api))
        self.assertIsNone(db.validate_session(streamlit, 'fp'))
        current = db.authenticate_api_email_credentials('user@example.com', 'new-password')
        new_api = api_auth.issue_api_token_for_login(current['id'], current['password_hash'])['access_token']
        new_streamlit = db.create_user_session_if_password_unchanged(current['id'], current['password_hash'], 'fp')
        import api_password_reset_service
        with self.assertRaises(api_password_reset_service.PasswordResetChallengeError):
            self.reset()
        self.assertEqual(api_auth.resolve_api_token(new_api), current['id'])
        self.assertIsNotNone(db.validate_session(new_streamlit, 'fp'))

    def test_credential_check_holds_writer_lock_through_insert(self):
        user = self.credentials()
        for kind in ('api', 'streamlit'):
            with self.subTest(kind=kind):
                # Reset runs only after issuance has acquired the writer lock and checked hash.
                checked, release, attempted, completed = Event(), Event(), Event(), Event()
                original = db._password_unchanged
                def check(*args):
                    result = original(*args)
                    checked.set()
                    if not release.wait(5):
                        raise AssertionError('issuance not released')
                    return result
                def issue():
                    if kind == 'api':
                        return api_auth.issue_api_token_for_login(user['id'], user['password_hash'])
                    return db.create_user_session_if_password_unchanged(user['id'], user['password_hash'], 'fp')
                def reset():
                    attempted.set()
                    # Exercise the actual transaction directly; bcrypt is already done.
                    db.complete_password_reset_with_challenge('one', self.hash, user['password_hash'], 'completed')
                    completed.set()
                with closing(db.get_connection()) as conn, conn:
                    conn.execute("UPDATE password_reset_challenges SET state='pending'")
                with patch.object(db, '_password_unchanged', side_effect=check), ThreadPoolExecutor(max_workers=2) as pool:
                    first = pool.submit(issue)
                    self.assertTrue(checked.wait(5))
                    second = pool.submit(reset)
                    try:
                        self.assertTrue(attempted.wait(5))
                        self.assertFalse(completed.wait(0.1))
                    finally:
                        release.set()
                    self.assertIsNotNone(first.result(timeout=5))
                    second.result(timeout=5)
                with closing(db.get_connection()) as conn:
                    self.assertEqual(conn.execute('SELECT count(*) FROM api_sessions').fetchone()[0], 0)
                    self.assertEqual(conn.execute('SELECT count(*) FROM user_sessions').fetchone()[0], 0)
