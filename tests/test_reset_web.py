import unittest
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from api_email_routes import router

class ResetWebTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(router)
        self.client = self.enterContext(TestClient(app))

    def test_page_security_and_shared_style(self):
        response = self.client.get('/auth/email/reset')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['referrer-policy'], 'no-referrer')
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertIn("img-src 'self'", response.headers['content-security-policy'])
        self.assertIn(Path('web/src/styles/tokens.css').read_text(), response.text)
        for part in ('safe-area-inset-bottom', 'prefers-color-scheme:dark', 'max-width:480px', 'aria-live="polite"', 'autocomplete="new-password"'):
            self.assertIn(part, response.text)
        self.assertNotIn('id="return"', response.text)
        self.assertIn('method="post" action="/auth/email/reset"', response.text)
        self.assertNotIn('__NONCE__', response.text)
        self.assertNotIn('https://', response.text)

    def test_only_original_png_assets_are_public(self):
        for name in ('qinndy-logo-primary.png','qinndy-logo-light.png'):
            response = self.client.get('/auth/email/assets/'+name)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['content-type'], 'image/png')
            self.assertEqual(response.content, (Path('brand_assets')/name).read_bytes())
        self.assertEqual(self.client.get('/auth/email/assets/database.db').status_code, 404)
        self.assertEqual(self.client.get('/auth/email/assets/.env').status_code, 404)
