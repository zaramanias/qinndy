import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import api_app
import db
from api_auth import issue_api_token
from api_receipt_lifecycle import ApiPendingReceipt
from receipt_models import ReceiptContext, ReceiptResult
from receipt_service import (ReceiptAnalysis, DuplicateReceiptFileError,
                             NoReceiptTextError, ReceiptPreparationError)


class ApiPrepareTests(unittest.TestCase):
    def setUp(self):
        # These legacy path tests already mock OCR/service execution.
        self.enterContext(patch("ocr.server_ocr_available", return_value=True))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for target, value in [('db.DB_PATH', str(self.folder / 'test.db')),
                              ('api_app._RECEIPT_STORAGE_ROOT', self.folder / 'storage' / 'users')]:
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch('api_admission.disk_usage', return_value=__import__('collections').namedtuple('usage','total used free')(100*1024**3,20*1024**3,80*1024**3))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            conn.execute("INSERT INTO users(id,username,name,password_hash) VALUES (7,'test','Test','unused')")
        self.token = issue_api_token(7)['access_token']
        self.headers = {'Authorization': 'Bearer ' + self.token}
        self.client = self.enterContext(TestClient(api_app.app))
        self.pending = ApiPendingReceipt('opaque-id',
            ReceiptAnalysis(ReceiptResult('Shop', 'groceries', 12.5, '2026-09-22'),
                            None, (), ReceiptContext('es', 'ES')),
            ReceiptResult('Original secret', 'other', 0, None),
            'private.jpg', 'private/path.jpg', 'private-hash')

    def upload(self, content=b'image', mime='image/png', filename='../../receipt.PNG', headers=None):
        return self.client.post('/receipts/prepare?user_id=999',
            headers=self.headers if headers is None else headers,
            files={'file': (filename, content, mime)})

    def test_success_contract_and_server_arguments(self):
        with patch('api_receipt_lifecycle.prepare_api_receipt', return_value=self.pending) as prepare:
            response = self.upload()
        self.assertEqual(response.status_code, 201)
        prepare.assert_called_once_with(7, self.folder / 'storage' / 'users' / '7', b'image', '.png')
        self.assertEqual(response.json(), {'pending_receipt_id': 'opaque-id', 'analysis': {
            'receipt': {'merchant': 'Shop', 'category': 'groceries', 'total': 12.5, 'date': '2026-09-22'},
            'context': {'language': 'es', 'country': 'ES'}, 'merchant_lookup_status': None, 'merchant_sources': []},
            'duplicate_status': None, 'duplicate_reason': None})
        for secret in ('private', 'prediction', 'user_id', 'file_hash', 'filename', 'Original secret'):
            self.assertNotIn(secret, response.text)

    def test_auth_rejects_before_lifecycle(self):
        for headers in ({}, {'Authorization': 'Bearer unknown'}, {'Authorization': 'Basic ' + self.token}):
            with patch('api_receipt_lifecycle.prepare_api_receipt') as prepare:
                response = self.upload(headers=headers)
                self.assertEqual(response.status_code, 401)
                prepare.assert_not_called()

    def test_upload_validation(self):
        for content, mime, name, status in [(b'', 'image/png', 'a.png', 400),
            (b'text', 'text/plain', 'a.png', 415),
            (b'image', 'image/png', '../../a.exe', 415),
            (b'x' * (20*1024*1024+1), 'image/png', 'a.png', 413)]:
            with self.subTest(status=status), patch('api_receipt_lifecycle.prepare_api_receipt') as prepare:
                self.assertEqual(self.upload(content, mime, name).status_code, status)
                prepare.assert_not_called()

    def test_domain_errors(self):
        for error, status, detail in [
            (DuplicateReceiptFileError('private/path'), 409, 'Receipt file already prepared or saved'),
            (NoReceiptTextError('private/path'), 422, 'No receipt text recognized'),
            (ReceiptPreparationError('parse'), 422, 'Receipt could not be parsed'),
            (ReceiptPreparationError('ocr'), 500, 'Receipt preparation failed'),
            (ReceiptPreparationError('file'), 500, 'Receipt preparation failed'),
        ]:
            with self.subTest(error=type(error), status=status), \
                 patch('api_receipt_lifecycle.prepare_api_receipt', side_effect=error), \
                 patch('receipt_service.cancel_receipt') as cleanup:
                response = self.upload()
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json(), {'detail': detail})
                cleanup.assert_not_called()
