"""Beta interpretation/currency/items: synthetic persisted evidence, no network."""
from dataclasses import replace
from datetime import date
import sqlite3
from unittest.mock import Mock
import pytest

from assistant_foundation import migrations, writer
from assistant_foundation.evidence_reader import EvidenceReader
from assistant_foundation.evidence_models import FieldEvidence
from assistant_foundation.expense_calculations import ExpenseCalculations
from assistant_foundation.expense_assistant import ExpenseAssistant
from assistant_foundation.expense_language import resolve_merchant, MerchantAmbiguity, simple_selection
from tests.test_expense_assistant_mvp import payload


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.delenv('QINNDY_DEFAULT_CURRENCY',raising=False)
    monkeypatch.setattr('assistant_foundation.intent_provider.urlopen',Mock(side_effect=AssertionError('no network')))


@pytest.fixture
def path(tmp_path):
    p=tmp_path/'beta.sqlite'
    with sqlite3.connect(p) as c:
        c.execute('PRAGMA foreign_keys=ON')
        c.execute("CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,company TEXT,category TEXT,amount REAL,filename TEXT,currency TEXT DEFAULT 'EUR',currency_source TEXT DEFAULT 'ACCOUNT_PRIMARY')")
        c.executemany('INSERT INTO expenses(id,user_id,date,company,category,amount,filename) VALUES(?,?,?,?,?,?,?)',[
            (1,7,'2026-10-15','Mercadona','groceries',40.97,'a.jpg'),
            (2,7,'2026-09-15','Mercadona','groceries',8.87,'b.jpg'),
            (3,7,'2026-10-14','Lidl','groceries',3.47,'c.jpg'),
            (4,7,'2026-10-10','Legacy','groceries',1,'old.jpg'),
            (5,8,'2026-10-15','Private','groceries',999,'secret.jpg')])
        c.commit();migrations.migrate(c)
        for eid, lines,total in [
            (1,['Mercadona','Cant Articulo Importe EUROS','2 LECHE ENTERA 3,00','1 LECHE SEMIDESNATADA 2,00','TOTAL 5,00'],5),
            (3,['Lidl','Cant Articulo Importe EUROS','2 LECHE 3,47','TOTAL 3,47'],3.47),
            (5,['Private','Cant Articulo Importe EUROS','90 LECHE 900,00','TOTAL 900,00'],900)]:
            writer.save(c,7 if eid!=5 else 8,eid,{'source':'receipt-ocr-v1','lines':lines,'raw_ocr':'\n'.join(lines)},total)
        c.commit()
    return p


def ask(path, question, *, cls=EvidenceReader, responses=None):
    provider=Mock()
    provider.interpret.side_effect=responses or AssertionError('simple path should not call model')
    calc=ExpenseCalculations(cls._from_authenticated_user(7,path))
    return ExpenseAssistant(calc,provider,today=date(2026,10,15)).ask(question),provider


def test_account_snapshot_beats_default_currency(path,monkeypatch):
    monkeypatch.setenv('QINNDY_DEFAULT_CURRENCY','GBP')
    r,p=ask(path,'сколько я потратил сегодня?')
    assert r['answer']=='Сегодня вы потратили 40,97 EUR.'
    assert r['data']['totals'][0]['currency_source']=='ACCOUNT_PRIMARY'
    assert r['data']['totals'][0]['currency_state']=='APPLICATION_RECORD'
    assert EvidenceReader._from_authenticated_user(7,path).get_expense(1).currency.status=='APPLICATION_RECORD'
    p.interpret.assert_not_called()


def test_unknown_preserved(path):
    with sqlite3.connect(path) as c:c.execute('UPDATE expenses SET currency=NULL,currency_source=NULL')
    r,_=ask(path,'сколько я потратил сегодня?')
    assert '€' not in r['answer'] and 'без указанной валюты' in r['answer']


def test_explicit_currency_not_overwritten(path,monkeypatch):
    monkeypatch.setenv('QINNDY_DEFAULT_CURRENCY','EUR')
    class Mixed(EvidenceReader):
        def _expense(self,row):
            e=super()._expense(row)
            return replace(e,currency=FieldEvidence('USD','VERIFIED')) if row['id']==3 else e
    r,_=ask(path,'сколько я потратил в этом месяце?',cls=Mixed)
    assert {t['currency'] for t in r['data']['totals']}=={'EUR','USD'}
    assert 'без общего итога' in r['answer']


@pytest.mark.parametrize('when,expected',[('сегодня','2026-10-15'),('вчера','2026-10-14'),('в этом месяце','2026-10-01'),('в прошлом месяце','2026-09-01'),('на этой неделе','2026-10-12'),('на прошлой неделе','2026-10-05'),('последние 7 дней','2026-10-09'),('последние 30 дней','2026-09-16')])
def test_simple_periods(path,when,expected):
    r,p=ask(path,'сколько я потратил '+when+'?')
    assert r['status']=='ANSWERED',r
    assert r['data']['period']['date_from']==expected
    p.interpret.assert_not_called()


def test_real_comparison(path,monkeypatch):
    monkeypatch.setenv('QINNDY_DEFAULT_CURRENCY','EUR')
    r,p=ask(path,'насколько больше я потратил в этом месяце чем в прошлом')
    assert r['status']=='ANSWERED',r
    assert r['data']['changes'][0]['difference']=='36.57'
    assert '36,57 EUR больше' in r['answer']
    p.interpret.assert_not_called()


@pytest.mark.parametrize('merchant,canonical',[('Mercadona','Mercadona'),('меркадона','Mercadona'),('меркадоне','Mercadona'),('меркадону','Mercadona'),('лидл','Lidl'),('лидле','Lidl')])
def test_merchant(path,merchant,canonical):
    r,_=ask(path,f'сколько я потратил в {merchant} в этом месяце?')
    assert r['status']=='ANSWERED',r
    assert canonical in r['answer']
    assert r['data']['coverage']['expense_count']==1


def test_ambiguous_merchant():
    with pytest.raises(MerchantAmbiguity):resolve_merchant('mercad',['Mercada','Mercado'])
    with pytest.raises(MerchantAmbiguity):resolve_merchant('Private',['Mercadona','Lidl'])


def test_milk_quantity_real_verified_rows(path):
    r,_=ask(path,'сколько молока я купил в этом месяце?')
    assert r['status']=='ANSWERED',r
    assert r['data']['quantities']==[{'value':'5','unit':'pcs'}]
    assert r['data']['matched_items']==3
    assert '5 ед.' in r['answer']


def test_milk_spend(path):
    r,_=ask(path,'сколько я потратил на молоко?')
    assert r['status']=='ANSWERED',r
    assert r['data']['totals'][0]['value']=='8.47'
    assert '8,47 EUR' in r['answer']
    assert 'DEFAULT_CURRENT_MONTH' in r['warnings']


def test_frequency_distinct_receipts(path):
    r,_=ask(path,'сколько раз я покупал молоко?')
    assert r['data']['receipt_count']==2
    assert r['data']['matched_items']==3
    assert '2 чеках' in r['answer']


def test_merchants(path):
    r,_=ask(path,'где я покупал молоко?')
    assert r['data']['merchants']==['Lidl','Mercadona']
    assert 'Private' not in str(r)


def test_merchant_item(path):
    r,_=ask(path,'сколько молока я купил в меркадоне?')
    assert r['data']['quantities']==[{'value':'3','unit':'pcs'}]
    assert r['data']['receipt_count']==1


def test_coverage_caveat(path):
    r,_=ask(path,'сколько молока я купил в этом месяце?')
    assert r['data']['coverage']['receipts_with_item_rows']==2
    assert r['data']['coverage']['expense_count']==3
    assert r['answer'].startswith('По сохранённым позициям чеков')


def test_no_matching_items(path):
    r,_=ask(path,'сколько хлеба я купил?',responses=[{'selected':[]}])
    assert r['status']=='ANSWERED' and 'не найдено' in r['answer']
    assert not r['data']['quantities']


def test_semantic_spanish_candidates_only(path):
    r,p=ask(path,'сколько молочки я купил?',responses=[{'selected':[0,1,2]}])
    assert r['status']=='ANSWERED',r
    assert r['data']['quantities']==[{'value':'5','unit':'pcs'}]
    prompt=p.interpret.call_args.args[0]
    assert 'LECHE' in prompt and '900' not in prompt and 'user_id' not in prompt
    assert all(e['relevance_source']=='AI_INFERRED_RELEVANCE' for e in r['data']['evidence_sample'])


@pytest.mark.parametrize('bad',[{'selected':[99]},{'selected':[True]},{'selected':[0],'total':999},{'selected':[0,0]}])
def test_invented_semantic_selection_rejected(path,bad):
    r,_=ask(path,'сколько молочки я купил?',responses=[bad])
    assert r['status']=='INVALID_MODEL_OUTPUT' and r['data'] is None


@pytest.mark.parametrize('bad',[{},payload(intent='FORECAST'),dict(payload(),answer='999999 EUR')])
def test_malformed_or_numeric_intent_rejected(path,bad):
    r,_=ask(path,'Подведи мои итоги за октябрь 2026',responses=[bad])
    assert r['status']=='INVALID_MODEL_OUTPUT'


def test_llm_fallback_source_of_totals(path):
    r,_=ask(path,'Подведи мои итоги за октябрь 2026',responses=[payload(first_period={'kind':'MONTH','phrase':'октябрь 2026'})])
    assert r['status']=='ANSWERED' and r['data']['totals'][0]['value']=='45.44'


def test_missing_quantities_do_not_become_one(path):
    class Missing(EvidenceReader):
        def _item(self,*args):
            return replace(super()._item(*args),purchase_quantity=FieldEvidence())
    r,_=ask(path,'сколько молока я купил?',cls=Missing)
    assert r['data']['quantities']==[]
    assert 'точное количество единиц не указано' in r['answer']


def test_incompatible_units_not_combined(path):
    class Units(EvidenceReader):
        def _item(self,*args):
            item=super()._item(*args)
            return replace(item,purchase_quantity=replace(item.purchase_quantity,unit='kg' if item.expense_id==1 else 'l'))
    r,_=ask(path,'сколько молока я купил?',cls=Units)
    assert {q['unit'] for q in r['data']['quantities']}=={'kg','l'}
    assert 'Разные единицы показаны отдельно' in r['answer']


def test_unverified_money_excluded(path):
    class Unverified(EvidenceReader):
        def _item(self,*args):
            i=super()._item(*args)
            return replace(i,monetary=replace(i.monetary,line_total=FieldEvidence('999','PARSED'))) if i.expense_id==1 else i
    r,_=ask(path,'сколько я потратил на молоко?',cls=Unverified)
    assert r['data']['totals'][0]['value']=='3.47'
    assert r['data']['coverage']['money_excluded_items']==2
    assert 'итог частичный' in r['answer']


def test_item_api_authenticated_scope_and_lazy_provider(path,monkeypatch):
    import db,api_auth,api_expense_assistant as route,api_admission
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    monkeypatch.setattr(db,'DB_PATH',str(path))
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE users(id INTEGER PRIMARY KEY,email TEXT,name TEXT,primary_currency TEXT)')
        conn.executemany('INSERT INTO users VALUES(?,?,?,?)', [(7,'a@example.test','A','EUR'), (8,'b@example.test','B','EUR')])
    monkeypatch.setattr(api_auth,'resolve_api_token',lambda token:{'A':7,'B':8}.get(token))
    # Admission itself covered by the existing SQLite security regressions;
    # this fixture only contains evidence tables.
    lease=Mock();lease.run.side_effect=lambda operation:operation()
    monkeypatch.setattr(api_admission,'admit_assistant',lambda uid:lease)
    factory=Mock(side_effect=AssertionError('no provider for reviewed labels'))
    monkeypatch.setattr(route,'create_provider',factory)
    monkeypatch.setattr(route.ExpenseAssistant,'__init__',_dated_init(route.ExpenseAssistant.__init__))
    app=FastAPI();app.include_router(route.router)
    with TestClient(app) as client:
        assert client.post('/assistant/expenses',json={'message':'сколько молока я купил?'}).status_code==401
        def request(token):
            return client.post('/assistant/expenses',headers={'Authorization':'Bearer '+token},json={'message':'сколько молока я купил?'})
        a=request('A');b=request('B')
        assert a.status_code==b.status_code==200
        assert a.json()['tool']=='receipt_items'
        assert a.json()['data']['quantities']==[{'value':'5','unit':'pcs'}]
        assert b.json()['data']['quantities']==[{'value':'90','unit':'pcs'}]
        factory.assert_not_called()
        assert client.post('/assistant/expenses',headers={'Authorization':'Bearer A'},json={'message':'x','user_id':8}).status_code==422


def _dated_init(original):
    def initialize(self,calculations,provider,**kwargs):
        original(self,calculations,provider,today=date(2026,10,15))
    return initialize


def test_semantic_selection_cannot_override_verified_quantity(path):
    class UnknownQty(EvidenceReader):
        def _item(self,*args):
            i=super()._item(*args)
            return replace(i,purchase_quantity=FieldEvidence('123','PARSED',unit='pcs'))
    r,_=ask(path,'сколько молочки я купил?',cls=UnknownQty,responses=[{'selected':[0,1,2]}])
    assert not r['data']['quantities'] and '123' not in r['answer']


def test_merchant_known_outside_period_returns_zero(path):
    r,_=ask(path,'сколько я потратил в лидле в прошлом месяце?')
    assert r['status']=='ANSWERED' and r['data']['coverage']['expense_count']==0
    assert 'Lidl' in r['answer']


def test_no_items_schema_safe_empty(tmp_path):
    p=tmp_path/'legacy.sqlite'
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,company TEXT,category TEXT,amount REAL,filename TEXT,currency TEXT DEFAULT 'EUR',currency_source TEXT DEFAULT 'ACCOUNT_PRIMARY')")
        c.execute("INSERT INTO expenses(id,user_id,date,company,category,amount,filename) VALUES(1,7,'2026-10-01','Mercadona','groceries',12,'x.jpg')")
    r,_=ask(p,'сколько молока я купил?')
    assert r['status']=='ANSWERED' and r['data']['matched_items']==0
    assert 'В старых чеках позиции могут отсутствовать' in r['answer']


def test_snapshot_currency_top_groups_comparison_and_list(path,monkeypatch):
    monkeypatch.setenv('QINNDY_DEFAULT_CURRENCY','EUR')
    for intent,text in [('TOP','Самые большие расходы за октябрь 2026'),('MOST','На что потратил больше всего за октябрь 2026'),('LIST','Покажи расходы за октябрь 2026')]:
        r,_=ask(path,text,responses=[payload(intent,first_period={'kind':'MONTH','phrase':'октябрь 2026'})])
        assert r['status']=='ANSWERED' and 'EUR' in r['answer']
        assert 'Валюта у этих записей не указана' not in r['answer']
        if intent=='LIST':
            assert r['data']['denominations'][0]['currency_source']=='ACCOUNT_PRIMARY'
    r,_=ask(path,'насколько больше я потратил в этом месяце чем в прошлом')
    assert r['data']['changes'][0]['currency_source']=='ACCOUNT_PRIMARY'


def test_explicit_unverified_currency_not_defaulted(path,monkeypatch):
    monkeypatch.setenv('QINNDY_DEFAULT_CURRENCY','EUR')
    class Explicit(EvidenceReader):
        def _expense(self,row):
            return replace(super()._expense(row),currency=FieldEvidence('USD','PARSED'))
    r,_=ask(path,'сколько я потратил сегодня?',cls=Explicit)
    assert not r['data']['totals'] and 'EUR' not in r['answer']


def test_provider_calls_share_deadline(monkeypatch):
    import json
    from assistant_foundation import intent_provider as module
    monkeypatch.setenv('OPENAI_API_KEY','fake-test-key')
    clock=[0.0];monkeypatch.setattr(module.time,'monotonic',lambda:clock[0])
    response=Mock()
    response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
    response.read.return_value=json.dumps({'status':'completed','output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':'{"selected":[]}'}]}]}).encode()
    transport=Mock(return_value=response);monkeypatch.setattr(module,'urlopen',transport)
    provider=module.OpenAIIntentProvider()
    provider.interpret('x',{},'x')
    assert transport.call_args.kwargs['timeout']==45
    clock[0]=40
    provider.interpret('x',{},'x')
    assert transport.call_args.kwargs['timeout']==5
    clock[0]=46
    with pytest.raises(module.ProviderFailure,match='DEADLINE'):provider.interpret('x',{},'x')
    assert transport.call_count==2


def test_ambiguous_merchant_assistant_does_not_guess(path):
    with sqlite3.connect(path) as c:
        c.execute("INSERT INTO expenses(id,user_id,date,company,category,amount,filename) VALUES(6,7,'2026-10-10','Mercada','groceries',1,'x.jpg')")
        c.execute("INSERT INTO expenses(id,user_id,date,company,category,amount,filename) VALUES(7,7,'2026-10-10','Mercado','groceries',1,'y.jpg')")
    r,_=ask(path,'сколько я потратил в mercad в этом месяце?')
    assert r['status']=='CLARIFICATION_REQUIRED' and r['data'] is None


def test_item_snapshot_rejects_instead_of_summing_partial_page(path):
    from assistant_foundation.evidence_reader import EvidenceReadError
    with sqlite3.connect(path) as c:
        c.executemany('INSERT INTO expenses(id,user_id,date,company,category,amount,filename) VALUES(?,?,?,?,?,?,?)',[(i,7,'2026-10-15','Mercadona','groceries',1,'x.jpg') for i in range(10,211)])
    reader=EvidenceReader._from_authenticated_user(7,path)
    with pytest.raises(EvidenceReadError,match='calculation_record_limit_exceeded'):
        reader.item_calculation_snapshot('2026-10-01','2026-11-01')
    r,_=ask(path,'сколько молока я купил?')
    assert r['status']=='TOOL_ERROR' and r['data'] is None


def test_llm_cannot_omit_explicit_month_and_use_default(path):
    r,_=ask(path,'Молоко сколько покупал в сентябре?',responses=[payload(intent='ITEM_QUANTITY',tool='receipt_items',item_phrase='Молоко',first_period=None)])
    assert r['status']=='CLARIFICATION_REQUIRED' and r['data'] is None


@pytest.mark.parametrize('phrase,category', [
    ('еду', 'groceries'),
    ('еда', 'groceries'),
    ('ЕДУ', 'groceries'),
    ('продукты', 'groceries'),
    ('Продукты / Супермаркет', 'groceries'),
    ('Кафе и рестораны', 'restaurants'),
    ('одежду', 'clothing'),
    ('транспорт', 'transport'),
    ('товары для дома', 'home'),
    ('Спорт', 'sports'),
])
def test_explicit_category_spend_uses_expenses_without_provider(path, phrase, category):
    with sqlite3.connect(path) as c:
        c.execute('INSERT INTO expenses(id,user_id,date,company,category,amount,filename) VALUES(?,?,?,?,?,?,?)',
                  (6, 7, '2026-10-12', 'SYNTHETIC SHOP', category, 12.25, 'manual expense'))
        other = 'restaurants' if category != 'restaurants' else 'home'
        c.execute('INSERT INTO expenses(id,user_id,date,company,category,amount,filename) VALUES(?,?,?,?,?,?,?)',
                  (7, 7, '2026-10-12', 'OTHER SYNTHETIC SHOP', other, 888, 'manual expense'))
    r, provider = ask(path, f'Сколько я потратил на {phrase} в этом месяце?')
    assert r['status'] == 'ANSWERED', r
    assert r['tool'] == 'spend_summary'
    assert r['data']['filters']['category'] == category
    assert r['data']['totals'][0]['value'] == ('57.69' if category == 'groceries' else '12.25')
    assert r['data']['coverage']['expense_count'] == (4 if category == 'groceries' else 1)
    assert 'DEFAULT_CURRENT_MONTH' not in r['warnings']
    provider.interpret.assert_not_called()


def test_category_spend_preserves_merchant_and_defaults_to_mtd(path):
    r, provider = ask(path, 'Сколько я потратила на еду в меркадоне в этом месяце?')
    assert r['status'] == 'ANSWERED', r
    assert r['data']['filters']['category'] == 'groceries'
    assert r['data']['filters']['merchant'] == 'mercadona'
    assert r['data']['totals'][0]['value'] == '40.97'
    provider.interpret.assert_not_called()
    r, provider = ask(path, 'Сколько я потратил на еду?')
    assert r['status'] == 'ANSWERED'
    assert r['data']['period'] == {'date_from':'2026-10-01','date_to_exclusive':'2026-10-16'}
    assert 'DEFAULT_CURRENT_MONTH_TO_DATE' in r['warnings']
    provider.interpret.assert_not_called()


@pytest.mark.parametrize('phrase', ['молоко', 'огурцы', 'еда для кошек', 'продукты для уборки'])
def test_whole_item_phrase_is_not_an_expense_category(phrase):
    r = simple_selection(f'Сколько я потратил на {phrase}?')
    assert r['intent'] == 'ITEM_SPEND' and r['tool'] == 'receipt_items'
    assert r['item_phrase'] == phrase
    assert r['category'] is None and r['category_phrase'] is None
