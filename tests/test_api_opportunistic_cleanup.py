import unittest
import db
from unittest.mock import patch

import tests.test_api_prepare as fixtures
from api_receipt_lifecycle import PendingCleanupResult


class OpportunisticCleanupTests(fixtures.ApiPrepareTests):
    def test_cleanup_order_user_root_and_failure_isolation(self):
        for outcome in (PendingCleanupResult(0, 0), PendingCleanupResult(1, 2), RuntimeError('private/path')):
            for endpoint in ('prepare', 'list'):
                with self.subTest(outcome=outcome, endpoint=endpoint):
                    calls = []
                    def cleanup(uid, root):
                        self.assertEqual(uid, 7)
                        self.assertEqual(root, self.folder / 'storage' / 'users' / '7')
                        calls.append('cleanup')
                        if isinstance(outcome, Exception):
                            raise outcome
                        return outcome
                    def prepare(*args):
                        calls.append('primary')
                        return self.pending
                    def listing(uid):
                        self.assertEqual(uid, 7)
                        calls.append('primary')
                        return [self.pending]
                    with patch('api_receipt_lifecycle.cleanup_expired_api_pending_receipts', side_effect=cleanup) as clean, \
                         patch('api_receipt_lifecycle.prepare_api_receipt', side_effect=prepare), \
                         patch('api_receipt_lifecycle.list_api_pending_receipts', side_effect=listing):
                        response = self.upload() if endpoint == 'prepare' else self.client.get(
                            '/receipts/pending?user_id=999', headers=self.headers)
                        clean.assert_called_once()
                    self.assertEqual(response.status_code, 201 if endpoint == 'prepare' else 200)
                    payload = response.json() if endpoint == 'prepare' else response.json()[0]
                    self.assertEqual(payload, {'pending_receipt_id': 'opaque-id', 'analysis': {
                        'receipt': {'merchant': 'Shop', 'category': 'groceries', 'total': 12.5, 'date': '2026-09-22'},
                        'context': {'language': 'es', 'country': 'ES'},
                        'merchant_lookup_status': None, 'merchant_sources': []},
            'duplicate_status': None, 'duplicate_reason': None})
                    self.assertEqual(calls, ['cleanup', 'primary'])

    def test_other_endpoints_and_unauthorized_requests_do_not_cleanup(self):
        with patch('api_receipt_lifecycle.cleanup_expired_api_pending_receipts') as cleanup:
            self.assertEqual(self.client.get('/health').status_code, 200)
            with patch('db.get_user_by_id', return_value={'id': 7, 'email': 'a@example.com', 'name': 'Test', 'primary_currency': None, 'currency_selection_required': True, 'currency_change_allowed': True}):
                self.assertEqual(self.client.get('/auth/me', headers=self.headers).status_code, 200)
            self.assertEqual(self.client.get('/expenses', headers=self.headers).status_code, 200)
            self.assertTrue(db.register_user('Login Test', 'test-password', 'login@example.com')[0])
            self.assertEqual(self.client.post('/auth/login', json={
                'email': 'login@example.com', 'password': 'test-password'}).status_code, 200)
            self.assertEqual(self.upload(headers={}).status_code, 401)
            self.assertEqual(self.client.get('/receipts/pending').status_code, 401)
            self.assertEqual(self.client.post('/auth/logout', headers=self.headers).status_code, 200)
            cleanup.assert_not_called()
