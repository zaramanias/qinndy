import unittest
import tempfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
import db
from api_auth import issue_api_token
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from api_app import app
from receipt_models import ReceiptContext, ReceiptResult
from receipt_service import ReceiptAnalysis, NoReceiptTextError, ReceiptParseError


class ApiAnalyzeTests(unittest.TestCase):
    def setUp(self):
        # These legacy path tests already mock OCR/service execution.
        self.enterContext(patch("ocr.server_ocr_available", return_value=True))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        db.register_user('Test', 'test-password', 'api@example.com')
        self.uid = db.authenticate('api@example.com', 'test-password')['id']
        self.token = issue_api_token(self.uid)['access_token']
        self.headers = {'Authorization': 'Bearer ' + self.token}
        self.client = self.enterContext(TestClient(app))
        self.analysis = ReceiptAnalysis(
            ReceiptResult('Shop', 'clothing', 12.5, '2026-09-21'),
            'found', ('https://one.example', 'https://two.example'), ReceiptContext('es', 'ES'))

    def test_success_and_temporary_path(self):
        paths = []
        data = b'\x89PNG\r\n\x1a\nmock image'
        def analyze(path):
            path = Path(path)
            paths.append(path)
            self.assertTrue(path.is_file())
            self.assertEqual(path.read_bytes(), data)
            return self.analysis
        with patch('receipt_service.analyze_receipt', side_effect=analyze) as mock:
            response = self.client.post('/receipts/analyze', headers=self.headers, files={'file': ('receipt.png', data, 'image/png')})
        mock.assert_called_once_with(str(paths[0]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            'receipt': {'merchant': 'Shop', 'category': 'clothing', 'total': 12.5, 'date': '2026-09-21'},
            'context': {'language': 'es', 'country': 'ES'},
            'merchant_lookup_status': 'found',
            'merchant_sources': ['https://one.example', 'https://two.example'],
        })
        self.assertFalse(paths[0].exists())
        self.assertFalse(paths[0].parent.exists())

    def test_invalid_uploads(self):
        for content, mime, status in [(b'', 'image/png', 400), (b'text', 'text/plain', 415),
                                      (b'x' * (20 * 1024 * 1024 + 1), 'image/jpeg', 413)]:
            with self.subTest(status=status), patch('receipt_service.analyze_receipt') as analyze:
                response = self.client.post('/receipts/analyze', headers=self.headers, files={'file': ('file', content, mime)})
                self.assertEqual(response.status_code, status)
                analyze.assert_not_called()

    def test_domain_errors_cleanup_and_safe_messages(self):
        for error, detail in [(NoReceiptTextError('secret'), 'No receipt text recognized'),
                              (ReceiptParseError('secret'), 'Receipt could not be parsed')]:
            paths = []
            def analyze(path):
                paths.append(Path(path))
                self.assertTrue(paths[-1].exists())
                raise error
            with self.subTest(error=type(error)), patch('receipt_service.analyze_receipt', side_effect=analyze):
                response = self.client.post('/receipts/analyze', headers=self.headers, files={'file': ('x.png', b'image', 'image/png')})
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json(), {'detail': detail})
                self.assertFalse(paths[0].exists())
                self.assertFalse(paths[0].parent.exists())

    def test_unexpected_error_is_not_success_and_cleans_up(self):
        paths = []
        def analyze(path):
            paths.append(Path(path))
            raise RuntimeError('internal secret')
        with TestClient(app, raise_server_exceptions=False) as client, \
             patch('receipt_service.analyze_receipt', side_effect=analyze):
            response = client.post('/receipts/analyze', headers=self.headers, files={'file': ('x.png', b'image', 'image/png')})
        self.assertEqual(response.status_code, 500)
        self.assertNotIn('internal secret', response.text)
        self.assertFalse(paths[0].exists())

    def assert_unauthorized_upload(self, headers):
        with patch('receipt_service.analyze_receipt') as analyze:
            response = self.client.post('/receipts/analyze', headers=headers,
                                        files={'file': ('x.png', b'image', 'image/png')})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {'detail': 'Invalid or expired authentication'})
        self.assertEqual(response.headers['www-authenticate'], 'Bearer')
        analyze.assert_not_called()

    def test_missing_invalid_malformed_auth(self):
        self.assert_unauthorized_upload({})
        for value in ('Bearer unknown', 'Basic ' + self.token, 'Bearer', 'Bearer ' + self.token + ' extra'):
            with self.subTest(scheme=value.split(' ')[0]):
                self.assert_unauthorized_upload({'Authorization': value})

    def test_expired_auth_does_not_analyze(self):
        with closing(db.get_connection()) as conn, conn:
            conn.execute('UPDATE api_sessions SET expires_at=?',
                         ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),))
        self.assert_unauthorized_upload(self.headers)

    def test_health_and_login_remain_public(self):
        response = self.client.get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})
        response = self.client.post('/auth/login', json={'email': 'api@example.com', 'password': 'test-password'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['token_type'], 'bearer')
