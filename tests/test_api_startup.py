import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import db
from api_app import app


class ApiStartupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'empty.db'
        self.enterContext(patch.object(db, 'DB_PATH', str(self.path)))

    def test_empty_db_initialized_once_per_lifecycle(self):
        self.assertFalse(self.path.exists())
        with patch.object(db, 'init_db', wraps=db.init_db) as initialize:
            with TestClient(app) as client:
                initialize.assert_called_once_with()
                for _ in range(3):
                    response = client.get('/health')
                    self.assertEqual((response.status_code, response.json()), (200, {'status': 'ok'}))
                initialize.assert_called_once_with()
                with closing(db.get_connection()) as conn:
                    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertTrue({'users', 'api_sessions', 'api_pending_receipts',
                                 'registration_challenges', 'password_reset_challenges'} <= tables)
            initialize.assert_called_once_with()
            with TestClient(app):
                self.assertEqual(initialize.call_count, 2)

    def test_init_failure_propagates(self):
        failure = RuntimeError('migration failed')
        with patch.object(db, 'init_db', side_effect=failure) as initialize:
            with self.assertRaises(RuntimeError) as caught:
                with TestClient(app):
                    self.fail('Startup must fail before serving')
            self.assertIs(caught.exception, failure)
            initialize.assert_called_once_with()

    def test_shutdown_preserves_data(self):
        with TestClient(app):
            with closing(db.get_connection()) as conn, conn:
                conn.execute("INSERT INTO users(username,name,password_hash) VALUES ('test','Test','unused')")
            with closing(db.get_connection()) as conn:
                before = list(conn.iterdump())
        with closing(db.get_connection()) as conn:
            self.assertEqual(list(conn.iterdump()), before)
