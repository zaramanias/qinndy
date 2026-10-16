import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime
from contextlib import closing
import db
from receipt_storage import save_upload


class StorageTests(unittest.TestCase):
    def test_timestamp_and_collision(self):
        with tempfile.TemporaryDirectory() as folder, patch('receipt_storage.datetime') as clock:
            clock.now.return_value = datetime(2026,9,11,18,30,45)
            first = save_upload(folder, b'first', '.JPG')
            second = save_upload(folder, b'second', '.JPG')
            self.assertEqual(first.name,'IMG_11-09-26-18-30-45.jpg')
            self.assertEqual(second.name,'IMG_11-09-26-18-30-45_1.jpg')
            self.assertEqual(first.read_bytes(),b'first')

    def test_hash_dedup_survives_editor_save(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(db,'DB_PATH',str(Path(folder)/'test.db')):
            db.init_db()
            db.register_user('Test','test-pass','test@example.com')
            uid=db.authenticate('test@example.com','test-pass')['id']
            digest='a'*64
            db.add_expense(uid,'2026-09-11','Test','Разное',1,'IMG_11-09-26-18-30-45.jpg',file_hash=digest)
            self.assertTrue(db.has_receipt_hash(uid,digest))
            original=db.get_user_expenses(uid); edited=original.copy();edited.loc[0,'Сумма (€)']=2
            db.sync_user_expenses(uid,edited,original)
            self.assertTrue(db.has_receipt_hash(uid,digest))
            with self.assertRaises(ValueError):
                db.add_expense(uid,'2026-09-11','Test','Разное',1,'IMG_11-09-26-18-30-46.jpg',file_hash=digest)
