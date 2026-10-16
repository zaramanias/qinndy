import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import db
from streamlit.testing.v1 import AppTest

class LanguageTests(unittest.TestCase):
    def test_language_login_and_policies(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(db,'DB_PATH',str(Path(tmp)/'db')):
            app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'agent_app.py')).run()
            for code, label in [('en','Sign in'),('es','Iniciar sesión'),('ru','Войти')]:
                app.selectbox(key='_language_select').set_value(code).run()
                self.assertFalse(app.exception)
                self.assertTrue(any(b.label==label for b in app.button))

    def test_language_survives_cookie_bridge(self):
        import persistent_auth
        with tempfile.TemporaryDirectory() as tmp, patch.object(db,'DB_PATH',str(Path(tmp)/'db')):
            db.init_db()
            db.register_user('Test','test-pass','test@example.com')
            app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'agent_app.py')).run()
            app.text_input[0].set_value('test@example.com')
            app.text_input[1].set_value('test-pass')
            next(b for b in app.button if b.label == 'Войти').click().run()
            with patch.object(persistent_auth, 'ENABLED', True), patch('streamlit.components.v1.declare_component', return_value=lambda **kw: None):
                app.selectbox(key='_language_select').set_value('es').run()
                self.assertEqual(app.session_state['ui_language'], 'es')
                self.assertFalse(app.exception)
            with patch.object(persistent_auth, 'ENABLED', True), patch('streamlit.components.v1.declare_component', return_value=lambda **kw: {'ok':True}):
                app.run()
                self.assertFalse(app.exception)
                self.assertEqual(app.selectbox(key='_language_select').value, 'es')
                self.assertTrue(any(b.label == 'Cerrar sesión' for b in app.button))
