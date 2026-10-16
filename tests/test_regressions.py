import tempfile
from contextlib import closing
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
import pandas as pd
import db
import mailer
from receipt_parser import parse_receipt


class ParserTests(unittest.TestCase):
    def test_money(self):
        for raw, expected in [('1.234,56', 1234.56), ('1 234,56', 1234.56), ('1,234.56',1234.56), ('-12,50', -12.5)]:
            with self.subTest(raw=raw):
                self.assertEqual(parse_receipt(['Mercadona', '11/09/2026', 'TOTAL '+raw]).total, expected)

    def test_invalid_and_missing_date(self):
        self.assertIsNone(parse_receipt(['Mercadona', '31/02/2026', 'TOTAL 12,50']).date)
        self.assertIsNone(parse_receipt([]).date)


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(db, 'DB_PATH', str(Path(self.tmp.name)/'test.db'))
        self.patch.start()
        db.init_db()
        db.register_user('Test', 'test-pass', 'test@example.com')
        self.uid = db.authenticate('test@example.com', 'test-pass')['id']
        db.add_expense(self.uid,'2026-09-11','A','Test',1,'a.png')

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_stale_snapshot_preserves_new_rows(self):
        original = db.get_user_expenses(self.uid)
        db.add_expense(self.uid,'2026-09-11','B','Test',2,'b.png')
        edited=original.copy(); edited.loc[0,'Сумма (€)']=3
        db.sync_user_expenses(self.uid,edited,original)
        result=db.get_user_expenses(self.uid)
        self.assertEqual(set(result['Организация']), {'A','B'})
        self.assertEqual(result.loc[result['Организация']=='A','id'].iloc[0], original['id'].iloc[0])

    def test_conflict_rolls_back(self):
        original = db.get_user_expenses(self.uid)
        edited=original.copy(); edited.loc[0,'Сумма (€)']=3
        db.sync_user_expenses(self.uid,edited,original)
        edited.loc[0,'Сумма (€)']=4
        with self.assertRaises(ValueError): db.sync_user_expenses(self.uid,edited,original)
        self.assertEqual(db.get_user_expenses(self.uid)['Сумма (€)'].iloc[0],3)

    def test_invalid_rows_do_not_destroy_data(self):
        original = db.get_user_expenses(self.uid)
        for column, value in [('Дата',None), ('Сумма (€)',float('nan')), ('Сумма (€)',float('inf')), ('Организация','')]:
            edited=original.copy();edited.loc[0,column]=value
            with self.assertRaises(ValueError): db.sync_user_expenses(self.uid,edited,original)
        self.assertEqual(len(db.get_user_expenses(self.uid)),1)

    def test_delete_and_add(self):
        original=db.get_user_expenses(self.uid)
        edited=original.copy();edited['id']=None;edited['Организация']='C'
        db.sync_user_expenses(self.uid,edited,original)
        self.assertEqual(db.get_user_expenses(self.uid)['Организация'].tolist(),['C'])

    def test_existing_email_is_rejected(self):
        for email in ['test@example.com', ' TEST@EXAMPLE.COM ']:
            self.assertTrue(db.email_exists(email))
            self.assertFalse(db.register_user('Other', 'other-pass', email)[0])
        self.assertIsNotNone(db.authenticate('test@example.com', 'test-pass'))
        with closing(db.get_connection()) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM users').fetchone()[0], 1)

    def test_existing_email_with_legacy_username_is_rejected(self):
        conn = db.get_connection()
        conn.execute("UPDATE users SET username='legacy-login' WHERE id=?", (self.uid,))
        conn.commit()
        conn.close()
        self.assertFalse(db.register_user('Other', 'other-pass', ' TEST@EXAMPLE.COM ')[0])

    def test_long_password(self):
        self.assertFalse(db.register_user('Test','я'*40,'long@example.com')[0])
        self.assertIsNone(db.authenticate('test@example.com','я'*40))

    def test_code_used_once_revokes_sessions(self):
        token=db.create_user_session(self.uid,'fp')
        code=db.create_password_reset_code('test@example.com')
        self.assertTrue(db.reset_password_with_email_code('test@example.com',code,'new-pass')[0])
        self.assertFalse(db.reset_password_with_email_code('test@example.com',code,'other-pass')[0])
        self.assertIsNone(db.validate_session(token,'fp'))

    def test_throttle(self):
        self.assertTrue(db.allow_auth_attempt('test','a',1,900))
        self.assertFalse(db.allow_auth_attempt('test','a',1,900))


class MailTests(unittest.TestCase):
    def test_ssl_context_and_timeout(self):
        with patch.object(mailer,'_use_resend',return_value=False), patch.object(mailer,'_smtp_configured',return_value=True), patch.object(mailer,'SMTP_FROM','test@example.com'), patch.object(mailer,'SMTP_PORT','465'), patch.object(mailer.smtplib,'SMTP_SSL') as smtp:
            self.assertTrue(mailer.send_registration_email('a@example.com','123456')[0])
            self.assertEqual(smtp.call_args.kwargs['timeout'],15)
            self.assertIsNotNone(smtp.call_args.kwargs['context'])

    def test_delivery_failure(self):
        with patch.object(mailer,'_use_resend',return_value=False), patch.object(mailer,'_smtp_configured',return_value=True), patch.object(mailer,'SMTP_FROM','test@example.com'), patch.object(mailer,'SMTP_PORT','465'), patch.object(mailer.smtplib,'SMTP_SSL',side_effect=OSError('private details')):
            ok,message=mailer.send_password_reset_email('a@example.com','123456')
            self.assertFalse(ok);self.assertNotIn('private details',message)



class AppTests(unittest.TestCase):
    def test_existing_email_does_not_send_registration_code(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as tmp, patch.object(db, 'DB_PATH', str(Path(tmp)/'ui.db')), patch.object(mailer, 'send_registration_email') as send:
            db.init_db()
            db.register_user('Existing', 'test-pass', 'existing@example.com')
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/'agent_app.py'), default_timeout=20).run()
            next(b for b in app.button if b.label == 'Регистрация').click().run()
            for field, value in zip(app.text_input, ['Other', ' EXISTING@EXAMPLE.COM ', '', 'other-pass', 'other-pass']):
                field.set_value(value)
            next(b for b in app.button if b.label == 'Отправить код').click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertTrue(any('уже зарегистрирован' in e.value for e in app.error))
            send.assert_not_called()
            self.assertNotIn('reg_code', app.session_state)

    def test_inline_registration_code_is_bound_to_email(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as tmp, patch.object(db, 'DB_PATH', str(Path(tmp)/'ui.db')), patch.object(mailer, 'send_registration_email', return_value=(True, 'ok')) as send:
            db.init_db()
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/'agent_app.py'), default_timeout=20).run()
            next(b for b in app.button if b.label == 'Регистрация').click().run()
            self.assertEqual([f.label for f in app.text_input], ['Ваше имя', 'Email', 'Код из письма', 'Пароль', 'Повторите пароль'])
            for field, value in zip(app.text_input, ['New User', 'new@example.com', '', 'test-pass', 'test-pass']):
                field.set_value(value)
            next(b for b in app.button if b.label == 'Отправить код').click().run()
            code = send.call_args.args[1]
            self.assertTrue(any('Код отправлен' in e.value for e in app.success))
            self.assertTrue(any('сек.' in e.value for e in app.caption))
            next(b for b in app.button if b.label == 'Отправить код').click().run()
            self.assertEqual(send.call_count, 1)
            self.assertTrue(any('таймера' in e.value for e in app.warning))
            self.assertEqual(app.text_input[0].value, 'New User')
            self.assertEqual(len(app.text_input), 5)
            app.text_input[1].set_value('changed@example.com')
            app.text_input[2].set_value(code)
            next(b for b in app.button if b.label == 'Регистрация').click().run()
            self.assertTrue(any('Сначала получите код' in e.value for e in app.error))
            self.assertFalse(db.email_exists('changed@example.com'))
            app.text_input[1].set_value('new@example.com')
            app.text_input[2].set_value('wrong')
            next(b for b in app.button if b.label == 'Регистрация').click().run()
            self.assertTrue(any('Неверный код' in e.value for e in app.error))
            self.assertFalse(db.email_exists('new@example.com'))
            app.text_input[2].set_value(code)
            next(b for b in app.button if b.label == 'Регистрация').click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertIsNotNone(db.authenticate('new@example.com', 'test-pass'))
            self.assertTrue(any('Регистрация прошла успешно' in e.value for e in app.success))
            self.assertNotIn('reg_code', app.session_state)

    def test_login_save_refresh_logout(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as tmp, patch.object(db,'DB_PATH',str(Path(tmp)/'ui.db')):
            db.init_db()
            db.register_user('UI Test','test-pass','ui@example.com')
            uid=db.authenticate('ui@example.com','test-pass')['id']
            db.add_expense(uid,'2026-09-11','Test','Разное',12,'test.png')
            app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'agent_app.py'),default_timeout=20).run()
            self.assertEqual(len(app.exception),0)
            if any(b.key == 'reject_cookies' for b in app.button):
                app.button(key='reject_cookies').click().run()
                self.assertEqual(len(app.exception),0)
            next(f for f in app.text_input if f.label == 'Email').set_value('ui@example.com')
            next(f for f in app.text_input if f.label == 'Пароль').set_value('test-pass')
            app.button(key='FormSubmitter:login_form-Войти').click().run()
            self.assertEqual(len(app.exception),0)
            self.assertEqual(app.session_state['user']['id'], uid)
            self.assertNotIn('session', app.query_params)
            app.session_state['last_processed_results']=[('success','private receipt')]
            revision = app.session_state.filtered_state.get('editor_revision', 0)
            app.session_state[f'expenses_editor_{uid}_ru_{revision}'] = {
                'edited_rows': {0: {'Организация': 'Edited', 'Сумма (€)': 15.0}},
                'added_rows': [], 'deleted_rows': []}
            next(b for b in app.button if b.label == '💾 Сохранить').click().run()
            self.assertEqual(len(app.exception),0)
            saved = db.get_user_expenses(uid)
            self.assertEqual(list(saved['Организация']), ['Edited'])
            self.assertEqual(list(saved['Сумма (€)']), [15.0])
            db.add_expense(uid,'2026-09-12','External','Разное',7,'manual')
            next(b for b in app.button if b.label == '🔄 Обновить таблицу').click().run()
            self.assertEqual(len(app.exception),0)
            self.assertEqual(set(app.dataframe[0].value['Организация']), {'Edited', 'External'})
            app.button(key='logout_btn').click().run()
            self.assertEqual(len(app.exception),0)
            self.assertIsNone(app.session_state['user'])
            self.assertNotIn('last_processed_results',app.session_state)
            self.assertNotIn('session_token',app.session_state)

if __name__ == '__main__': unittest.main()
