from unittest.mock import patch
import tempfile
from pathlib import Path
import unittest

from fastapi.testclient import TestClient

from api_app import app


class ApiHealthTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch('db.DB_PATH', str(Path(folder.name) / 'test.db')))

    def test_health(self):
        with TestClient(app) as client:
            response = client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
