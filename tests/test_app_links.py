import os
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from api_app_links import router
from api_email_routes import email_form

class AppLinksTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(router)
        self.client = self.enterContext(TestClient(app))

    def test_apple_association_exact_reset_only(self):
        response = self.client.get('/.well-known/apple-app-site-association')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['content-type'], 'application/json')
        self.assertEqual(response.json()['applinks']['details'], [{
            'appID': '9JUHVK6F4K.com.qinndy.mobile', 'paths': ['/auth/email/reset']}])

    def test_android_requires_real_fingerprints(self):
        for value in ('', 'placeholder', 'AA:BB', ':'.join(['AA'] * 32) + ',bad'):
            with patch.dict(os.environ, {'QINNDY_ANDROID_SHA256_CERT_FINGERPRINTS': value}):
                response = self.client.get('/.well-known/assetlinks.json')
                self.assertEqual(response.json(), [])
                self.assertEqual(response.headers['cache-control'], 'no-store')
        value = ':'.join(['AB'] * 32)
        with patch.dict(os.environ, {'QINNDY_ANDROID_SHA256_CERT_FINGERPRINTS': value}):
            response = self.client.get('/.well-known/assetlinks.json')
            self.assertEqual(response.json()[0]['target'], {
                'namespace': 'android_app', 'package_name': 'com.example.docagent_mobile',
                'sha256_cert_fingerprints': [value]})

    def test_web_reset_confirmation_and_safe_fragment_submission(self):
        page = email_form('reset')
        html = page.body.decode()
        for part in ('name="confirmation"', "password!==fields.get('confirmation')", 'new TextEncoder().encode(password).length>72', 'location.hash.slice(1)', 'history.replaceState', 'fetch(location.pathname'):
            self.assertIn(part, html)
        self.assertEqual(page.headers['referrer-policy'], 'no-referrer')
        self.assertNotIn('name="confirmation"', email_form('registration').body.decode())
