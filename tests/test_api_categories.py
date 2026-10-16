import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from api_app import app
from categories import CANONICAL_CATEGORIES
from i18n import CATEGORY_TRANSLATIONS


class ApiCategoriesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch('db.DB_PATH', str(Path(folder.name) / 'test.db')))

    def test_public_ordered_complete_contract(self):
        with TestClient(app) as client:
            response = client.get('/categories')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        ids = [item['id'] for item in data]
        self.assertEqual(ids, list(CANONICAL_CATEGORIES))
        self.assertEqual(len(ids), len(set(ids)))
        for item in data:
            self.assertEqual(set(item), {'id', 'labels'})
            self.assertEqual(set(item['labels']), {'ru', 'en', 'es'})
            self.assertEqual(item['labels'], CATEGORY_TRANSLATIONS[item['id']])
            self.assertTrue(all(isinstance(label, str) and label for label in item['labels'].values()))
            self.assertNotEqual(item['id'], item['labels']['ru'])
        clothing = next(item for item in data if item['id'] == 'clothing')
        self.assertEqual(clothing['labels'], {'ru': 'Одежда', 'en': 'Clothing', 'es': 'Ropa'})

    def test_only_canonical_ids_even_if_extra_translation_exists(self):
        with patch.dict(CATEGORY_TRANSLATIONS, {'Custom': {'ru': 'Своя', 'en': 'Custom', 'es': 'Personal'}}), \
             patch('db.get_user_expenses', side_effect=AssertionError('No user data lookup')), \
             TestClient(app) as client:
            response = client.get('/categories', headers={'Authorization': 'Bearer invalid'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item['id'] for item in response.json()], list(CANONICAL_CATEGORIES))
