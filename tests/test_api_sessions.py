import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import db


class ApiSessionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, 'DB_PATH', str(Path(folder.name) / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            for uid in (1, 2):
                conn.execute('INSERT INTO users(id,username,name,password_hash) VALUES (?,?,?,?)',
                             (uid, str(uid), 'Test', 'unused-test-hash'))
        self.future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        self.hash = hashlib.sha256(b'test-bearer-token').hexdigest()
        self.other_hash = hashlib.sha256(b'other-token').hexdigest()

    def test_create_validate_and_idempotent_init(self):
        db.create_api_session(1, self.hash, self.future)
        db.init_db()
        self.assertEqual(db.get_api_session_user_id(self.hash), 1)

    def test_unknown_hash(self):
        self.assertIsNone(db.get_api_session_user_id(self.hash))

    def test_expired(self):
        expired = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        db.create_api_session(1, self.hash, expired)
        self.assertIsNone(db.get_api_session_user_id(self.hash))

    def test_delete_single(self):
        db.create_api_session(1, self.hash, self.future)
        db.create_api_session(1, self.other_hash, self.future)
        db.delete_api_session(self.hash)
        db.delete_api_session(self.hash)
        self.assertIsNone(db.get_api_session_user_id(self.hash))
        self.assertEqual(db.get_api_session_user_id(self.other_hash), 1)

    def test_delete_user_sessions_isolated(self):
        third = hashlib.sha256(b'third-token').hexdigest()
        db.create_api_session(1, self.hash, self.future)
        db.create_api_session(1, third, self.future)
        db.create_api_session(2, self.other_hash, self.future)
        db.delete_user_api_sessions(1)
        self.assertIsNone(db.get_api_session_user_id(self.hash))
        self.assertIsNone(db.get_api_session_user_id(third))
        self.assertEqual(db.get_api_session_user_id(self.other_hash), 2)

    def test_only_hash_stored(self):
        db.create_api_session(1, self.hash, self.future)
        with closing(db.get_connection()) as conn:
            row = dict(conn.execute('SELECT * FROM api_sessions').fetchone())
        self.assertEqual(set(row), {'token_hash', 'user_id', 'created_at', 'expires_at'})
        self.assertEqual(row['token_hash'], self.hash)
        self.assertNotIn('test-bearer-token', str(row))
        self.assertIsNotNone(datetime.fromisoformat(row['created_at']).tzinfo)
        with self.assertRaises(ValueError):
            db.create_api_session(1, 'test-bearer-token', self.future)

    def test_foreign_key_and_cascade(self):
        with self.assertRaises(sqlite3.IntegrityError):
            db.create_api_session(999, self.hash, self.future)
        db.create_api_session(1, self.hash, self.future)
        with closing(db.get_connection()) as conn, conn:
            conn.execute('DELETE FROM users WHERE id=1')
            self.assertEqual(conn.execute('SELECT count(*) FROM api_sessions').fetchone()[0], 0)

    def test_expiry_timezone_normalization(self):
        expiry = (datetime.now(timezone.utc) + timedelta(hours=1)).astimezone(timezone(timedelta(hours=3)))
        db.create_api_session(1, self.hash, expiry.isoformat())
        self.assertEqual(db.get_api_session_user_id(self.hash), 1)
        with closing(db.get_connection()) as conn:
            stored = conn.execute('SELECT expires_at FROM api_sessions').fetchone()[0]
        self.assertEqual(datetime.fromisoformat(stored).utcoffset(), timedelta(0))
