"""Consumer wording, grounded in existing real calculations; fake selection only."""
from dataclasses import replace
from datetime import date
import copy
import sqlite3
from unittest.mock import Mock
import pytest

from assistant_foundation.evidence_reader import EvidenceReader
from assistant_foundation.evidence_models import FieldEvidence
from assistant_foundation.expense_calculations import ExpenseCalculations
from assistant_foundation.expense_assistant import ExpenseAssistant, Selection, render, _number
from assistant_foundation.expense_tools import ExpenseToolDispatcher
from tests.test_expense_assistant_mvp import payload


class VerifiedCurrency(EvidenceReader):
    def _expense(self, row):
        return replace(super()._expense(row), currency=FieldEvidence('EUR','VERIFIED'))


class UncertainCurrency(EvidenceReader):
    def _expense(self, row):
        return replace(super()._expense(row), currency=FieldEvidence('EUR','UNCERTAIN'))


@pytest.fixture
def path(tmp_path):
    p=tmp_path/'wording.sqlite'
    with sqlite3.connect(p) as c:
        c.execute('CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,company TEXT,category TEXT,amount REAL,filename TEXT)')
        c.executemany('INSERT INTO expenses VALUES(?,?,?,?,?,?,?)',[
            (1,7,'2026-10-15','Mercadona','groceries',40.97,'one.jpg'),
            (2,7,'2026-09-15','Mercadona','groceries',8.87,'two.jpg'),
            (3,8,'2026-10-15','Other user','home',900,'private.jpg')])
    return p


def reply(path, question, *, verified=True, reader=None, **controls):
    cls=reader or (VerifiedCurrency if verified else EvidenceReader)
    calc=ExpenseCalculations(cls._from_authenticated_user(7,path))
    provider=Mock();provider.interpret.return_value=payload(**controls)
    return ExpenseAssistant(calc,provider,today=date(2026,10,15)).ask(question)


def today(path, **kwargs):
    return reply(path,'Сколько я потратил сегодня?', first_period={'kind':'TODAY','phrase':'сегодня'},**kwargs)


def assert_consumer(text):
    for technical in ('≤','дата <','date_to','VERIFIED','UNCERTAIN','UNKNOWN','номиналь',
                      'полнота истории','Итоги записанных','evidence','coverage'):
        assert technical not in text


def test_today_verified_exact(path):
    result=today(path)
    assert result['answer']=='Сегодня вы потратили 40,97 EUR.'
    assert_consumer(result['answer'])


def test_today_unknown_exact_and_internal_evidence_unchanged(path):
    result=today(path,verified=False)
    assert result['answer']=='Я пока не могу надёжно посчитать расходы за сегодня. Расходы без указанной валюты не включены в денежные итоги: 1.'
    assert_consumer(result['answer'])
    assert not result['data']['totals']
    assert result['data']['coverage']['money_excluded_records']==1
    assert result['data']['period']=={'date_from':'2026-10-15','date_to_exclusive':'2026-10-16'}
    assert result['data']['coverage']['complete_history'] is False
    assert result['data']['coverage']['item_completeness']=='NOT_ASSESSED'
    assert any(w.startswith('UNKNOWN_CURRENCY') for w in result['warnings'])


def test_uncertain_currency_never_becomes_eur(path):
    result=today(path,reader=UncertainCurrency)
    assert '€' not in result['answer'] and 'EUR' not in result['answer']
    assert 'без указанной валюты' in result['answer']


def test_zero_natural_no_money_or_currency_disclaimer(path):
    with sqlite3.connect(path) as c:c.execute('DELETE FROM expenses WHERE user_id=7')
    result=today(path,verified=False)
    assert result['answer']=='Сегодня сохранённых расходов пока нет.'


def test_month_total(path):
    result=reply(path,'Сколько потратил за октябрь 2026?',first_period={'kind':'MONTH','phrase':'октябрь 2026'})
    assert result['answer']=='За октябрь 2026 года вы потратили 40,97 EUR.'


def test_category_total(path):
    with sqlite3.connect(path) as c:c.execute('UPDATE expenses SET amount=186.4 WHERE id=1')
    result=reply(path,'Сколько на продукты в этом месяце?',first_period={'kind':'THIS_MONTH','phrase':'этом месяце'},
                 category_phrase='продукты',category='groceries')
    assert result['answer']=='На продукты в этом месяце ушло 186,40 EUR.'


def test_merchant_total(path):
    with sqlite3.connect(path) as c:c.execute('UPDATE expenses SET amount=74.2 WHERE id=1')
    result=reply(path,'Сколько в Mercadona за октябрь 2026?',first_period={'kind':'MONTH','phrase':'октябрь 2026'},merchant_phrase='Mercadona')
    assert result['answer']=='В Mercadona за октябрь 2026 года вы потратили 74,20 EUR.'


def test_most_category(path):
    with sqlite3.connect(path) as c:c.execute('UPDATE expenses SET amount=186.4 WHERE id=1')
    result=reply(path,'На что больше всего в этом месяце?',intent='MOST',first_period={'kind':'THIS_MONTH','phrase':'этом месяце'})
    assert result['answer']=='Больше всего в этом месяце вы потратили на продукты — 186,40 EUR.'


def comparison(path, verified=True):
    return reply(path,'Сравни прошлый месяц и этот месяц',verified=verified,intent='COMPARE',
        first_period={'kind':'LAST_MONTH','phrase':'прошлый месяц'},second_period={'kind':'THIS_MONTH','phrase':'этот месяц'})


def test_period_comparison_backend_difference(path):
    result=comparison(path)
    assert result['answer']=='В этом месяце вы потратили на 32,10 EUR больше, чем в прошлом месяце.'
    assert result['data']['changes'][0]['difference']=='32.10'
    assert_consumer(result['answer'])


def test_comparison_unknown_and_zero_difference_keep_currency_caveat(path):
    with sqlite3.connect(path) as c:c.execute('UPDATE expenses SET amount=40.97 WHERE id=2')
    result=comparison(path,verified=False)
    assert 'столько же' not in result['answer'] and 'без указанной валюты' in result['answer']
    assert not result['data']['changes']
    assert '€' not in result['answer']


def test_unknown_calculation_does_not_invent_zero(path):
    with sqlite3.connect(path) as c:c.execute('UPDATE expenses SET amount=NULL WHERE id=1')
    result=today(path)
    assert result['answer']=='Я пока не могу надёжно посчитать расходы за сегодня.'
    assert '0,00' not in result['answer'] and '€' not in result['answer']


def test_excluded_records_material_caveat(path):
    with sqlite3.connect(path) as c:c.execute("INSERT INTO expenses VALUES(4,7,'2026-10-15','Broken','home',NULL,'broken.jpg')")
    result=today(path)
    assert result['answer'].startswith('Сегодня вы потратили 40,97 EUR.')
    assert 'Часть расходов' in result['answer']
    assert result['data']['coverage']['money_excluded_records']==1


def test_explanation_only_when_explicit_and_tool_result_not_mutated(path):
    calc=ExpenseCalculations(VerifiedCurrency._from_authenticated_user(7,path))
    tool=ExpenseToolDispatcher(calc).execute('spend_summary',{'date_from':'2026-10-15','date_to':'2026-10-16'})
    original=copy.deepcopy(tool)
    selection=Selection.model_validate(payload(first_period={'kind':'TODAY','phrase':'сегодня'}))
    ordinary=render(selection,tool,tool['warnings'],question='Сколько потратил сегодня?')
    detail=render(selection,tool,tool['warnings'],question='Как ты посчитал расходы сегодня? Какие расходы вошли в сумму?')
    assert ordinary=='Сегодня вы потратили 40,97 EUR.'
    assert 'Я использовал сохранённые в qinndy расходы: 1' in detail
    assert 'Номера записей: 1' in detail
    assert tool==original


def test_explicit_explanation_through_same_assistant_path(path):
    result=reply(path,'Как ты посчитал расходы сегодня?',first_period={'kind':'TODAY','phrase':'сегодня'})
    assert result['tool_calls']==1 and 'Я использовал' in result['answer']


def test_number_presentation_preserves_decimal_precision():
    assert _number('40.97','ru')=='40,97'
    assert _number('0.3','ru')=='0,30'
    assert _number('0.0001','ru')=='0,0001'
    assert _number('40.97','en')=='40.97'


def test_count_omits_irrelevant_currency_warning_but_keeps_metadata(path):
    result=reply(path,'Сколько расходов сегодня?',verified=False,intent='COUNT',first_period={'kind':'TODAY','phrase':'сегодня'})
    assert result['answer']=='Сегодня у вас 1 сохранённый расход.'
    assert any(w.startswith('UNKNOWN_CURRENCY') for w in result['warnings'])


@pytest.mark.parametrize('intent',['LIST','TOP','GROUP'])
def test_empty_page_does_not_claim_no_expenses(path,intent):
    result=reply(path,'Покажи расходы сегодня',intent=intent,offset=20,first_period={'kind':'TODAY','phrase':'сегодня'})
    assert result['answer']=='На этой странице расходов нет.'


def test_empty_merchant_result_preserves_filter_scope(path):
    result=reply(path,'Сколько в Aldi сегодня?',merchant_phrase='Aldi',first_period={'kind':'TODAY','phrase':'сегодня'})
    assert result['status']=='CLARIFICATION_REQUIRED'
    assert 'название магазина' in result['answer']


def test_multiple_filters_preserved_in_presentation(path):
    result=reply(path,'Сколько на продукты в Mercadona сегодня?',merchant_phrase='Mercadona',category_phrase='продукты',category='groceries',
                 first_period={'kind':'TODAY','phrase':'сегодня'})
    assert 'Mercadona' in result['answer'] and 'на продукты' in result['answer']
    assert '40,97 EUR' in result['answer']


def test_large_decimal_magnitude_not_rounded_by_rendering():
    from decimal import Decimal
    raw='123456789012345678901234567890.1234'
    assert _number(Decimal('-'+raw).copy_abs(),'ru')==raw.replace('.',',')
