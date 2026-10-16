import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
import pandas as pd
import db
from finance_assistant import summarize

class AssistantTests(unittest.TestCase):
    def test_exact_summary(self):
        frame = pd.DataFrame([{'Дата':'2026-09-01','Категория':'Еда','Сумма (€)':0.1},
                              {'Дата':'2026-09-02','Категория':'Еда','Сумма (€)':0.2}])
        self.assertEqual(summarize(frame)['total'], '0.30')
        self.assertEqual(summarize(frame)['months'], {'2026-09':'0.30'})

    def test_ui_current_user_only(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as tmp, patch.object(db, 'DB_PATH', str(Path(tmp)/'test.db')):
            db.init_db()
            db.register_user('Test', 'test-pass', 'test@example.com')
            uid = db.authenticate('test@example.com', 'test-pass')['id']
            db.add_expense(uid, '2026-09-01', 'Shop', 'Еда', 12, 'Вручную')
            db.register_user('Other', 'test-pass', 'other@example.com')
            other = db.authenticate('other@example.com', 'test-pass')['id']
            db.add_expense(other, '2026-09-01', 'Private', 'Еда', 900, 'Вручную')
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'agent_app.py'), default_timeout=20).run()
            app.text_input[0].set_value('test@example.com')
            app.text_input[1].set_value('test-pass')
            next(b for b in app.button if b.label == 'Войти').click().run()
            self.assertFalse(app.exception)
            self.assertTrue(any(t.label == '💬 Ассистент' for t in app.tabs))
            with patch('finance_assistant.complete', return_value='{}'), patch('finance_assistant.ask', return_value='Ваши расходы: 12 €.') as mock:
                app.chat_input[0].set_value('Сколько потрачено?').run()
                self.assertFalse(app.exception)
                self.assertEqual(mock.call_args.args[0]['current']['total'], '12.00')


class QueryTests(unittest.TestCase):
    def test_filters_and_comparison(self):
        from expense_queries import select, comparison
        f = pd.DataFrame([{'Дата':'2026-08-01','Организация':'Amazon','Категория':'Дом','Сумма (€)':10},
                          {'Дата':'2026-09-01','Организация':'Amazon','Категория':'Дом','Сумма (€)':15},
                          {'Дата':'2026-09-02','Организация':'Other','Категория':'Еда','Сумма (€)':99}])
        a = summarize(select(f, {'start':'2026-09-01','merchant':'amazon'}))
        b = summarize(select(f, {'end':'2026-08-31','merchant':'amazon'}))
        self.assertEqual(a['total'], '15.00')
        self.assertEqual(comparison(a,b)['change_percent'], '50.00')
        with self.assertRaises(ValueError):
            select(f, {'user_id':'other'})
        self.assertTrue(select(f, {'merchant':'.*'}).empty)

    def test_statement_is_not_clarification(self):
        from finance_assistant import answer_question
        import json
        f = pd.DataFrame([{'id':1,'Дата':'2026-09-01','Организация':'Charter','Категория':'Еда','Сумма (€)':15}])
        plans = [json.dumps({'clarification':'Данные доступны.'}),
                 json.dumps({'merchant':'Charter','start':'2026-09-01','end':'2026-09-30','clarification':None})]
        with patch('finance_assistant.complete', side_effect=plans), patch('finance_assistant.ask', return_value='Покупки найдены.'):
            answer, evidence = answer_question(f, [], 'Покажи чартер за сентябрь', ['2026-09-01','2026-09-30'])
        self.assertIn('15.00', answer)
        self.assertEqual(evidence[0]['id'], 1)

    def test_grocery_aliases_merge(self):
        f = pd.DataFrame([{'Дата':'2026-09-01','Категория':'Продукты и супермаркет','Сумма (€)':12.90},
                          {'Дата':'2026-09-02','Категория':'Продукты / Супермаркет','Сумма (€)':15.01}])
        self.assertEqual(summarize(f)['categories'], {'groceries':'27.91'})


    def test_charter_does_not_invent_restaurant_filter(self):
        import json
        from finance_assistant import answer_question
        from expense_queries import ground_category
        f = pd.DataFrame([{'id':1,'Дата':'2026-09-09','Организация':'Charter','Категория':'groceries','Сумма (€)':15.01}])
        plan = {'merchant':'Charter','category':'restaurants','start':'2026-09-01','end':'2026-09-30'}
        with patch('finance_assistant.complete', return_value=json.dumps(plan)), patch('finance_assistant.ask', return_value='Найдено.'):
            answer, evidence = answer_question(f, [], 'Покажи мои траты в чартер за сентябрь')
        self.assertIn('15.01', answer)
        self.assertNotIn('Кафе', answer)
        self.assertEqual(len(evidence), 1)
        self.assertEqual(ground_category(plan, 'Покажи Charter в категории кафе')['category'], 'restaurants')


    def test_direct_corte_total_without_clarification(self):
        from finance_assistant import answer_question
        from expense_queries import direct_merchant_plan
        f = pd.DataFrame([{'id':1,'Дата':'2025-09-01','Организация':'El Corte Inglés','Категория':'Дом','Сумма (€)':10},
                          {'id':2,'Дата':'2026-09-01','Организация':'El Corte Inglés','Категория':'Дом','Сумма (€)':20}])
        with patch('finance_assistant.complete') as planner, patch('finance_assistant.ask', return_value='Итого 30 евро.'):
            answer, evidence = answer_question(f, [], 'Привет, сколько я потратил на корте инглес')
        planner.assert_not_called()
        self.assertIn('30.00', answer)
        self.assertEqual(len(evidence), 2)
        self.assertIsNone(direct_merchant_plan(f, 'Сколько я потратил на корте инглес за сентябрь'))


    def test_top_category_shows_only_winning_receipts(self):
        from finance_assistant import answer_question
        f = pd.DataFrame([{'id':1,'Дата':'2026-09-01','Организация':'A','Категория':'groceries','Сумма (€)':100},
                          {'id':2,'Дата':'2025-09-01','Организация':'B','Категория':'groceries','Сумма (€)':79.37},
                          {'id':3,'Дата':'2026-09-01','Организация':'C','Категория':'restaurants','Сумма (€)':156.26}])
        with patch('finance_assistant.complete') as model:
            answer, evidence = answer_question(f, [], 'На что я трачу больше всего денег')
        model.assert_not_called()
        self.assertIn('179.37', answer)
        self.assertNotIn('Кафе', answer)
        self.assertEqual({r['id'] for r in evidence}, {1,2})

class AssistantTranslationTests(unittest.TestCase):
    def test_model_receives_translated_categories_without_changing_report(self):
        from finance_assistant import ask

        report = {
            'filters': {'merchant': "McDonald's", 'category': 'restaurants'},
            'current': {'categories': {'restaurants': '28.27'}, 'total': '28.27'},
            'previous': {'categories': {'restaurants': '10.00'}},
            'comparison': {'category_changes_eur': {'restaurants': '18.27'}},
        }

        for lang, label in [
            ('es', 'Cafeterías / Bares / Restaurantes'),
            ('en', 'Cafés / Bars / Restaurants'),
        ]:
            with (
                self.subTest(lang=lang),
                patch('i18n.language', return_value=lang),
                patch('finance_assistant.language', return_value=lang),
                patch('finance_assistant.complete', return_value='OK') as model,
            ):
                ask(report, [], 'Expenses?')
                payload = model.call_args.args[0][0]['content']

                self.assertIn(label, payload)
                self.assertNotIn('restaurants', payload)
                self.assertIn("McDonald's", payload)
                self.assertIn('28.27', payload)

        self.assertEqual(report['filters']['category'], 'restaurants')
