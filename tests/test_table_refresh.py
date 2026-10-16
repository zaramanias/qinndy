import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import db
from streamlit.testing.v1 import AppTest


class RefreshTests(unittest.TestCase):
    def test_add_refreshes_table_without_losing_draft(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(db, 'DB_PATH', str(Path(folder)/'test.db')):
            db.init_db()
            db.register_user('Test', 'test-pass', 'test@example.com')
            uid = db.authenticate('test@example.com', 'test-pass')['id']
            db.add_expense(uid, '2026-09-11', 'Old', 'Разное', 5, 'manual')
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/'agent_app.py'), default_timeout=20).run()
            app.text_input[0].set_value('test@example.com')
            app.text_input[1].set_value('test-pass')
            next(b for b in app.button if b.label == 'Войти').click().run()
            app.session_state[f'expenses_editor_{uid}_ru_0'] = {'edited_rows': {0: {'Организация': 'Edited'}}, 'added_rows': [], 'deleted_rows': []}
            next(f for f in app.text_input if f.label == 'Организация / Описание').set_value('New')
            next(b for b in app.button if b.label == '➕ Добавить запись').click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertTrue(any('Расход успешно добавлен: New' in message.value for message in app.success))
            self.assertEqual(len(app.session_state[f'expenses_snapshot_{uid}']), 2)
            self.assertEqual(list(app.dataframe[0].value['Организация']), ['New', 'Edited'])
            next(b for b in app.button if b.label == '💾 Сохранить').click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(set(db.get_user_expenses(uid)['Организация']), {'Edited', 'New'})
