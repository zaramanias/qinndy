import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import closing

import db
import persistent_auth as auth
from starlette.applications import Starlette
from starlette.testclient import TestClient


class CookieTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(db, 'DB_PATH', str(Path(self.tmp.name)/'cookies.db'))
        self.db_patch.start()
        db.init_db()
        db.register_user('Cookie User', 'test-pass', 'cookie@example.com')
        self.uid = db.authenticate('cookie@example.com', 'test-pass')['id']
        self.fp = hashlib.sha256(b'').hexdigest()
        self.token = db.create_user_session(self.uid, self.fp)
        self.client = TestClient(auth.CookieMiddleware(Starlette()), base_url='https://example.com')
        self.headers = {'Origin': 'https://example.com', 'X-Docagent-Request': '1'}

    def tearDown(self):
        self.client.close()
        self.db_patch.stop()
        self.tmp.cleanup()

    def exchange(self, ticket=None):
        return self.client.post(auth.ENDPOINT, json={'action':'set', 'ticket':ticket or auth.issue_ticket(self.token)}, headers=self.headers)

    def test_consent_screen_then_login(self):
        from streamlit.testing.v1 import AppTest
        with patch.object(auth, 'ENABLED', False):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/'agent_app.py')).run()
            self.assertFalse(app.exception)
            next(b for b in app.button if b.key == 'accept_cookies').click().run()
            self.assertFalse(app.exception)
            self.assertTrue(any(b.label == 'Войти' for b in app.button))

    def test_reject_removes_login_cookie(self):
        self.exchange()
        response = self.client.post(auth.ENDPOINT, json={'action':'reject'}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.cookies.get(auth.CONSENT_COOKIE), 'rejected')
        self.assertIsNone(self.client.cookies.get(auth.COOKIE_NAME))

    def test_consent_cookie(self):
        response = self.client.post(auth.ENDPOINT, json={'action':'consent'}, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.cookies.get(auth.CONSENT_COOKIE), auth.CONSENT_VERSION)
        self.assertNotIn(auth.COOKIE_NAME, response.cookies)
        self.assertIn('HttpOnly', response.headers['set-cookie'])

    def test_lan_consent_roundtrip_and_reload(self):
        from streamlit.testing.v1 import AppTest
        from streamlit.runtime.context import ContextProxy
        origin = 'http://192.168.1.154:8502'
        headers = {'Origin': origin, 'X-Docagent-Request': '1'}
        with TestClient(auth.CookieMiddleware(Starlette()), base_url=origin) as client:
            for action, expected in [('consent', auth.CONSENT_VERSION), ('reject', 'rejected')]:
                with self.subTest(action=action):
                    response = client.post(auth.ENDPOINT, json={'action': action}, headers=headers)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(client.cookies.get(auth.CONSENT_COOKIE), expected)
                    cookie = response.headers['set-cookie']
                    for flag in ('HttpOnly', 'SameSite=strict', 'Max-Age=15552000', 'Path=/'):
                        self.assertIn(flag, cookie)
                    self.assertNotIn('Secure', cookie)
                    check = client.post(auth.ENDPOINT, json={'action': 'verify_consent', 'ticket': action}, headers=headers)
                    self.assertEqual(check.json(), {'ok': True})
                    # New Streamlit session reads the cookie again, not previous session_state.
                    with patch.object(auth, 'ENABLED', True), patch.object(ContextProxy, 'cookies',
                         new_callable=lambda: property(lambda _: {auth.CONSENT_COOKIE: expected})):
                        app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/'agent_app.py'), default_timeout=20).run()
                        self.assertFalse(app.exception)
                        self.assertEqual(app.session_state['cookies_accepted'], action == 'consent')
                        self.assertFalse(any(b.key == 'accept_cookies' for b in app.button))
            client.cookies.clear()
            self.assertEqual(client.post(auth.ENDPOINT, json={'action': 'verify_consent', 'ticket': 'consent'}, headers=headers).json(), {'ok': False})
            for action in ('set', 'clear', 'language'):
                self.assertEqual(client.post(auth.ENDPOINT, json={'action': action}, headers=headers).status_code, 403)
            self.assertEqual(client.post(auth.ENDPOINT, json={'action': 'consent'},
                headers={**headers, 'Origin': 'http://evil.example'}).status_code, 403)
            self.assertEqual(client.post(auth.ENDPOINT, json={'action': 'consent'},
                headers={'Origin': origin}).status_code, 403)

    def test_bridge_ack_closes_banner_on_rerun_only_when_verified(self):
        from streamlit.testing.v1 import AppTest
        from streamlit.runtime.context import ContextProxy
        for verified in (False, True):
            with self.subTest(verified=verified), patch.object(auth, 'ENABLED', True), \
                 patch.object(ContextProxy, 'cookies', new_callable=lambda: property(lambda _: {})), \
                 patch('streamlit.components.v1.declare_component', return_value=lambda **_: {'ok': verified}):
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/'agent_app.py'), default_timeout=20)
                app.session_state['cookie_action'] = {'action': 'consent', 'key': 'test'}
                app.run()
                self.assertFalse(app.exception)
                if verified:
                    self.assertTrue(app.session_state['cookies_accepted'])
                    self.assertNotIn('cookie_action', app.session_state)
                    self.assertFalse(any(b.key == 'accept_cookies' for b in app.button))
                else:
                    self.assertNotIn('cookies_accepted', app.session_state)
                    self.assertIn('cookie_action', app.session_state)
                    self.assertTrue(app.error)

    def test_cookie_flags_and_ticket_single_use(self):
        ticket = auth.issue_ticket(self.token)
        response = self.exchange(ticket)
        self.assertEqual(response.status_code, 200)
        cookie = response.headers['set-cookie']
        for flag in ['HttpOnly', 'Secure', 'SameSite=strict', 'Max-Age=604800', 'Path=/']:
            self.assertIn(flag, cookie)
        self.assertNotIn(self.token, response.text)
        self.assertEqual(self.exchange(ticket).status_code, 400)

    def test_reject_foreign_origin_and_public_http(self):
        ticket = auth.issue_ticket(self.token)
        response = self.client.post(auth.ENDPOINT, json={'action':'set','ticket':ticket}, headers={**self.headers, 'Origin':'https://evil.example'})
        self.assertEqual(response.status_code,403)
        with TestClient(auth.CookieMiddleware(Starlette()), base_url='http://example.com') as client:
            response = client.post(auth.ENDPOINT,json={'action':'set','ticket':ticket},headers={'Origin':'http://example.com','X-Docagent-Request':'1'})
            self.assertEqual(response.status_code,403)

    def test_tunnel_https_from_both_local_addresses(self):
        for peer in ('127.0.0.1', '::1'):
            with self.subTest(peer=peer), TestClient(
                auth.with_local_proxy(Starlette()), base_url='http://example.com',
                client=(peer, 12345),
            ) as client:
                headers = {**self.headers, 'X-Forwarded-Proto': 'https'}
                response = client.post(auth.ENDPOINT, json={
                    'action': 'set', 'ticket': auth.issue_ticket(self.token),
                }, headers=headers)
                self.assertEqual(response.status_code, 200)
                self.assertIn('Secure', response.headers['set-cookie'])
                self.assertIn('HttpOnly', response.headers['set-cookie'])
                self.assertEqual(client.post(auth.ENDPOINT, json={'action': 'consent'},
                    headers={**headers, 'Origin': 'https://evil.example'}).status_code, 403)

    def test_untrusted_peer_cannot_spoof_https(self):
        with TestClient(auth.with_local_proxy(Starlette()), base_url='http://example.com',
                        client=('203.0.113.10', 12345)) as client:
            response = client.post(auth.ENDPOINT, json={'action': 'consent'},
                headers={**self.headers, 'X-Forwarded-Proto': 'https'})
            self.assertEqual(response.status_code, 403)

    def test_localhost_cookie(self):
        with TestClient(auth.CookieMiddleware(Starlette()), base_url='http://localhost') as client:
            response = client.post(auth.ENDPOINT,json={'action':'set','ticket':auth.issue_ticket(self.token)},headers={'Origin':'http://localhost','X-Docagent-Request':'1'})
            self.assertEqual(response.status_code,200)
            self.assertIn('HttpOnly',response.headers['set-cookie'])
            self.assertNotIn('Secure',response.headers['set-cookie'])

    def test_logout_revokes_cookie_session(self):
        self.exchange()
        response=self.client.post(auth.ENDPOINT,json={'action':'clear'},headers=self.headers)
        self.assertEqual(response.status_code,200)
        self.assertIn('Max-Age=0',response.headers['set-cookie'])
        self.assertIsNone(db.validate_session(self.token,self.fp))

    def test_password_reset_revokes_pending_ticket(self):
        ticket=auth.issue_ticket(self.token)
        code=db.create_password_reset_code('cookie@example.com')
        self.assertTrue(db.reset_password_with_email_code('cookie@example.com',code,'new-pass')[0])
        self.assertEqual(self.exchange(ticket).status_code,400)

    def test_expired_session_and_ticket(self):
        ticket=auth.issue_ticket(self.token)
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE cookie_tickets SET expires_at=0')
        self.assertEqual(self.exchange(ticket).status_code,400)
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE user_sessions SET expires_at=0')
        self.assertIsNone(db.validate_session(self.token,self.fp))

    def test_expired_cookie_shows_login_and_clears_private_state(self):
        from streamlit.testing.v1 import AppTest
        from streamlit.runtime.context import ContextProxy
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE user_sessions SET expires_at=0')
        with patch.object(auth, 'ENABLED', True), patch.object(ContextProxy, 'cookies', new_callable=lambda: property(lambda _: {auth.COOKIE_NAME: self.token, auth.CONSENT_COOKIE: auth.CONSENT_VERSION})):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/'agent_app.py'), default_timeout=20)
            app.session_state['last_processed_results'] = [('success', 'private receipt')]
            app.run()
            self.assertEqual(len(app.exception), 0)
            self.assertIsNone(app.session_state['user'])
            self.assertNotIn('last_processed_results', app.session_state)
            self.assertTrue(any(button.label == 'Войти' for button in app.button))
            app.run()
            self.assertEqual(len(app.exception), 0)

    def test_fresh_streamlit_connection_restores_from_cookie(self):
        from streamlit.testing.v1 import AppTest
        from streamlit.runtime.context import ContextProxy
        response=self.exchange()
        token=self.client.cookies.get(auth.COOKIE_NAME)
        self.assertEqual(response.status_code,200)
        with patch.object(auth, 'ENABLED', True), patch.object(ContextProxy,'cookies',new_callable=lambda: property(lambda _: {auth.COOKIE_NAME:token, auth.CONSENT_COOKIE:auth.CONSENT_VERSION})):
            for _ in range(2):
                app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'agent_app.py'), default_timeout=20).run()
                self.assertEqual(len(app.exception),0)
                self.assertTrue(any(button.key == 'logout_btn' for button in app.button))
                self.assertEqual(app.session_state['user']['id'], self.uid)


if __name__ == '__main__': unittest.main()

class CapabilityTests(unittest.TestCase):
    def test_server_capability_survives_module_reimport(self):
        from types import SimpleNamespace
        from streamlit import runtime
        import runpy
        server = SimpleNamespace(_docagent_cookie_enabled=True)
        with patch.object(runtime, 'exists', return_value=True), patch.object(runtime, 'get_instance', return_value=server):
            fresh = runpy.run_path(str(Path(auth.__file__)))
            self.assertFalse(fresh['ENABLED'])
            self.assertTrue(fresh['is_enabled']())
        with patch.object(runtime, 'exists', return_value=False):
            self.assertFalse(fresh['is_enabled']())
