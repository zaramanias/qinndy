import hashlib
import tempfile
import unittest
from datetime import date
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import db
from receipt_models import ReceiptContext, ReceiptResult
from receipt_service import ReceiptAnalysis
from streamlit.testing.v1 import AppTest


class ConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.db_patch = patch.object(db, 'DB_PATH', str(self.folder / 'test.db'))
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        db.init_db()
        db.register_user('Test', 'test-pass', 'test@example.com')
        self.uid = db.authenticate('test@example.com', 'test-pass')['id']
        self.raw_ocr = "  SHOP  \nTOTAL 1.234,56\n5/9/2615:25"
        self.uploads = []
        for i in range(2):
            upload = BytesIO(f'image {i}'.encode())
            upload.name = f'input{i}.jpg'
            self.uploads.append(upload)
        def save(folder, data, ext):
            path = self.folder / (hashlib.sha256(data).hexdigest() + ext)
            path.write_bytes(data)
            return path
        for mock in [patch('streamlit.file_uploader', return_value=self.uploads),
                     patch('receipt_storage.save_upload', side_effect=save),
                     patch('receipt_service.analyze_receipt', return_value=ReceiptAnalysis(
                         ReceiptResult('Не найдено', '', 0, None), None, (), context=ReceiptContext(), raw_ocr=self.raw_ocr))]:
            mock.start()
            self.addCleanup(mock.stop)
        self.app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'agent_app.py'), default_timeout=20).run()
        next(f for f in self.app.text_input if f.label == 'Email').set_value('test@example.com')
        next(f for f in self.app.text_input if f.label == 'Пароль').set_value('test-pass')
        next(b for b in self.app.button if b.label == 'Войти').click().run()
        next(b for b in self.app.button if b.label == '🚀 Обработать чеки').click().run()
        self.assertEqual(len(self.app.exception), 0)

    def pending(self):
        return self.app.session_state[f'pending_receipts_{self.uid}']

    def test_raw_ocr_is_available_for_each_pending_receipt_after_rerun(self):
        self.app.run()
        self.assertEqual(len(self.app.exception), 0)
        debug_blocks = [block for block in self.app.expander if block.label == '🔧 OCR debug']
        self.assertEqual(len(debug_blocks), 2)
        self.assertEqual([block.code[0].value for block in debug_blocks], [self.raw_ocr] * 2)
        self.assertEqual([item['raw_ocr'] for item in self.pending()], [self.raw_ocr] * 2)
        self.assertTrue(db.get_user_expenses(self.uid).empty)

    def test_analysis_waits_and_corrections_are_saved(self):
        self.assertTrue(db.get_user_expenses(self.uid).empty)
        self.assertEqual(len(self.pending()), 2)
        first, second = self.pending()
        prefix = 'pending_' + first['id']
        self.app.date_input(key=prefix + '_date').set_value(date(2026, 9, 20))
        self.app.text_input(key=prefix + '_merchant').set_value('Corrected')
        self.app.selectbox(key=prefix + '_category').select('sports')
        self.app.number_input(key=prefix + '_amount').set_value(23.5)
        self.app.button(key=prefix + '_save').click().run()
        self.assertEqual(len(self.app.exception), 0)
        rows = db.get_user_expenses(self.uid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows.iloc[0]['Организация'], 'Corrected')
        self.assertEqual(rows.iloc[0]['Сумма (€)'], 23.5)
        self.assertEqual(rows.iloc[0]['Категория'], 'sports')
        self.assertEqual(str(rows.iloc[0]['Дата'])[:10], '2026-09-20')
        self.assertTrue(db.has_receipt_hash(self.uid, first['file_hash']))
        self.assertTrue(Path(first['path']).exists())
        self.assertEqual([p['id'] for p in self.pending()], [second['id']])

    def test_cancel_removes_only_selected_file(self):
        first, second = self.pending()
        self.app.button(key='pending_' + first['id'] + '_cancel').click().run()
        self.assertEqual(len(self.app.exception), 0)
        self.assertTrue(db.get_user_expenses(self.uid).empty)
        self.assertFalse(Path(first['path']).exists())
        self.assertTrue(Path(second['path']).exists())
        self.assertEqual([p['id'] for p in self.pending()], [second['id']])

    def test_invalid_confirmation_remains_pending(self):
        first = self.pending()[0]
        self.app.button(key='pending_' + first['id'] + '_save').click().run()
        self.assertEqual(len(self.app.exception), 0)
        self.assertEqual(len(self.pending()), 2)
        self.assertTrue(db.get_user_expenses(self.uid).empty)
        self.assertTrue(Path(first['path']).exists())

    def test_category_notifications_use_display_labels_without_search_details(self):
        cases = [
            (None, 'Alcampo', 'groceries', 'success',
             'Категория магазина Alcampo определена: Продукты / Супермаркет.'),
            ('not_configured', 'Alcampo', 'groceries', 'success',
             'Категория магазина Alcampo определена: Продукты / Супермаркет.'),
            ('invalid_name', 'Alcampo', 'groceries', 'success',
             'Категория магазина Alcampo определена: Продукты / Супермаркет.'),
            ('found', 'C&A', 'clothing', 'success',
             'Категория магазина C&A уточнена по интернет-поиску: Одежда.'),
            ('ambiguous', 'LUNA AZUL', 'other', 'warning',
             'Интернет-поиск не дал надёжного ответа для LUNA AZUL. Категория по чеку: Разное — проверьте её.'),
            ('unavailable', 'LUNA AZUL', 'groceries', 'warning',
             'Интернет-поиск не дал надёжного ответа для LUNA AZUL. Категория по чеку: Продукты / Супермаркет — проверьте её.'),
        ]
        for status, merchant, category, level, expected in cases:
            with self.subTest(status=status):
                self.app.session_state[f'pending_receipts_{self.uid}'] = []
                analysis = ReceiptAnalysis(
                    ReceiptResult(merchant, category, 12.5, '2026-09-21'),
                    status, ('https://source.example/private-details',), ReceiptContext(),
                )
                with patch('receipt_service.analyze_receipt', return_value=analysis), \
                     patch('merchant_memory.lookup_rule', return_value=None):
                    next(b for b in self.app.button if b.label == '🚀 Обработать чеки').click().run()
                self.assertEqual(len(self.app.exception), 0)
                self.assertEqual(self.app.session_state['last_processed_results'],
                                 [(level, expected)] * len(self.uploads))
                messages = [item.value for item in getattr(self.app, level)]
                self.assertEqual(messages.count(expected), len(self.uploads))
                self.app.run()
                self.assertEqual(len(self.app.exception), 0)
                self.assertEqual([item.value for item in getattr(self.app, level)].count(expected),
                                 len(self.uploads))
                rendered = ' '.join(item.value for kind in ('info', 'warning', 'success')
                                    for item in getattr(self.app, kind))
                self.assertNotIn('https://source.example', rendered)
                self.assertNotIn('Источники:', rendered)
                self.assertTrue(db.get_user_expenses(self.uid).empty)
