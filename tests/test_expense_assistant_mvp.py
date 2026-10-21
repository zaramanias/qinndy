"""MVP tool/selection/HTTP contracts; no real provider, no production startup."""
from dataclasses import asdict,replace
from datetime import date
import copy,json,sqlite3
from unittest.mock import Mock

import pytest
from assistant_foundation.evidence_reader import EvidenceReader
from assistant_foundation.evidence_models import FieldEvidence
from assistant_foundation.expense_calculations import ExpenseCalculations
from assistant_foundation.expense_assistant import ExpenseAssistant,Selection
from assistant_foundation.expense_tools import ExpenseToolDispatcher,SCHEMAS
from assistant_foundation.expense_periods import map_period,PeriodError
from assistant_foundation.intent_provider import ProviderFailure


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import assistant_foundation.intent_provider as p
    monkeypatch.setattr(p,'urlopen',Mock(side_effect=AssertionError('real provider forbidden')))


@pytest.fixture
def database(tmp_path):
    path=tmp_path/'mvp.sqlite'
    # Defaults exist only in this invented mathematical fixture; not core schema.
    with sqlite3.connect(path) as c:
        c.execute('''CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,
            company TEXT,category TEXT,amount REAL,filename TEXT,currency TEXT DEFAULT 'EUR',currency_source TEXT DEFAULT 'ACCOUNT_PRIMARY')''')
        c.executemany('INSERT INTO expenses(id,user_id,date,company,category,amount,filename) VALUES(?,?,?,?,?,?,?)',[
            (1,10,'2026-09-01','Aldi','groceries',0.1,'a.jpg'),
            (2,10,'2026-09-20','Aldi','groceries',0.2,'b.jpg'),
            (3,10,'2026-09-30','Cafe','restaurants',12.3,'manual expense'),
            (4,10,'2026-08-15','Aldi','groceries',5,'c.jpg'),
            (5,20,'2026-09-25','PRIVATE OTHER USER','groceries',999,'secret.jpg')])
    return path


@pytest.fixture
def calculations(database):return ExpenseCalculations(EvidenceReader._from_authenticated_user(10,database))


def payload(intent='SPEND',**changes):
    tools={'SPEND':'spend_summary','COUNT':'spend_summary','TOP':'top_expenses','GROUP':'spend_by_group',
           'MOST':'spend_by_group','COMPARE':'compare_periods','LIST':'list_expenses'}
    d=dict(status='SUPPORTED',intent=intent,tool=tools.get(intent),language='ru',
           first_period={'kind':'MONTH','phrase':'сентябрь 2026'},second_period=None,
           merchant_phrase=None,category_phrase=None,category=None,
           group_by='category' if intent in ('GROUP','MOST') else None,limit=None,offset=None)
    d.update(changes);return d


def ask(calculations,text,p=None):
    provider=Mock();provider.interpret.return_value=p or payload()
    assistant=ExpenseAssistant(calculations,provider,today=date(2026,10,5))
    return assistant.ask(text),provider


@pytest.mark.parametrize('intent,text,tool,extra',[
    ('SPEND','Сколько потратил в сентябрь 2026?','spend_summary',{}),
    ('SPEND','Сколько потратил в Aldi за сентябрь 2026?','spend_summary',{'merchant_phrase':'Aldi'}),
    ('SPEND','Сколько потратил на продукты за сентябрь 2026?','spend_summary',{'category_phrase':'продукты','category':'groceries'}),
    ('TOP','Самые большие расходы за сентябрь 2026','top_expenses',{}),
    ('COUNT','Сколько расходов за сентябрь 2026','spend_summary',{}),
    ('MOST','На что потратил больше всего за сентябрь 2026','spend_by_group',{}),
    ('COMPARE','Сравни август 2026 и сентябрь 2026','compare_periods',{
        'first_period':{'kind':'MONTH','phrase':'август 2026'},'second_period':{'kind':'MONTH','phrase':'сентябрь 2026'}}),
    ('LIST','Перечисли последние расходы за сентябрь 2026','list_expenses',{}),
])
def test_eight_scenarios(calculations,intent,text,tool,extra):
    result,provider=ask(calculations,text,payload(intent,**extra))
    assert result['status']=='ANSWERED' and result['tool']==tool and result['tool_calls']==1
    assert provider.interpret.call_count==1
    assert result['answer'] and 'полнота истории' not in result['answer']
    assert '≤' not in result['answer'] and 'номинальные' not in result['answer']
    assert '€' not in result['answer']
    if intent != 'COUNT': assert 'EUR' in result['answer']
    instructions=provider.interpret.call_args.args[2]
    assert all(name in instructions for name in SCHEMAS)
    assert '2026-10-05' in instructions
    assert 'db_path' not in json.dumps(result) and 'user_id' not in json.dumps(result)


def test_filters_and_amounts_only_backend(calculations):
    a,_=ask(calculations,'Потратил в Aldi в сентябрь 2026?',payload(merchant_phrase='Aldi'))
    assert a['data']['totals'][0]['value']=='0.3'
    b,_=ask(calculations,'Потратил на продукты в сентябрь 2026?',payload(category_phrase='продукты',category='groceries'))
    assert b['data']['totals'][0]['value']=='0.3'
    assert '12,30' not in a['answer'] and '0,30' in a['answer']


def test_most_group_rank_not_first_lexical_page(calculations,database):
    # Winner must be found across all groups, despite small page limit and
    # groceries sorting before restaurants in the original group operation.
    with sqlite3.connect(database) as c:c.execute("INSERT INTO expenses(id,user_id,date,company,category,amount,filename) VALUES(6,10,'2026-09-10','Zulu','zzz_custom',100,'z.jpg')")
    result,_=ask(calculations,'На что больше всего за сентябрь 2026?',payload('MOST',limit=1))
    group=result['data']['groups'][0]
    assert group['key']=='zzz_custom' and group['total']['value']=='100.0'
    assert result['data']['summary']['coverage']['expense_count']==4


@pytest.mark.parametrize('kind,phrase,start,end',[
    ('MONTH','сентябре 2026','2026-09-01','2026-10-01'),
    ('MONTH','September 2026','2026-09-01','2026-10-01'),
    ('MONTH','septiembre 2026','2026-09-01','2026-10-01'),
    ('MONTH','2026-09','2026-09-01','2026-10-01'),
    ('RANGE','с 2026-09-01 по 2026-09-30','2026-09-01','2026-10-01'),
    ('RANGE','[2026-09-01,2026-10-01)','2026-09-01','2026-10-01'),
    ('LAST_MONTH','прошлый месяц','2026-09-01','2026-10-01'),
    ('THIS_MONTH','этот месяц','2026-10-01','2026-10-06'),
    ('TODAY','сегодня','2026-10-05','2026-10-06'),
    ('YESTERDAY','вчера','2026-10-04','2026-10-05'),
    ('LAST_DAYS','последние 7 дней','2026-09-29','2026-10-06'),
    ('YEAR','2024','2024-01-01','2025-01-01'),
])
def test_backend_period_mapping(kind,phrase,start,end):
    assert map_period(kind,phrase,date(2026,10,5))[:2]==(start,end)


def test_period_source_binding_and_relative_inputs(calculations):
    p=payload(first_period={'kind':'LAST_MONTH','phrase':'прошлый месяц'})
    result,_=ask(calculations,'Сколько потратил за прошлый месяц?',p)
    assert result['data']['period']=={'date_from':'2026-09-01','date_to_exclusive':'2026-10-01'}
    result,_=ask(calculations,'Подведи итоги',payload())
    assert result['status']=='INVALID_MODEL_OUTPUT' and result['tool_calls']==0
    result,_=ask(calculations,'Сколько потратил?',payload(first_period=None))
    assert result['status']=='ANSWERED'
    assert 'DEFAULT_CURRENT_MONTH_TO_DATE' in result['warnings']


def test_year_assumption_disclosed(calculations):
    result,_=ask(calculations,'Сколько потратил в сентябре?',payload(first_period={'kind':'MONTH','phrase':'сентябре'}))
    assert 'YEAR_ASSUMED_FROM_BACKEND_DATE' in result['warnings'] and 'год' in result['answer']


@pytest.mark.parametrize('kind,phrase',[
    ('MONTH','январь и февраль 2026'),('LAST_DAYS','последние 1000 дней'),
    ('RANGE','с 2026-02-30 по 2026-03-05'),('RANGE','с 2024-01-01 по 2026-01-01'),
    ('THIS_MONTH','прошлый месяц'),('MONTH','2026-13'),
])
def test_unsupported_dates_clarify(kind,phrase):
    with pytest.raises(PeriodError):map_period(kind,phrase,date(2026,10,5))


def test_stub_unsupported_and_empty(calculations):
    p=payload(status='UNSUPPORTED',intent=None,tool=None,first_period=None)
    result,_=ask(calculations,'Какой бюджет рекомендуешь?',p)
    assert result['status']=='UNSUPPORTED' and result['tool_calls']==0 and result['data'] is None
    empty,_=ask(calculations,'Потратил в июле 2026?',payload(first_period={'kind':'MONTH','phrase':'июле 2026'}))
    assert empty['data']['coverage']['expense_count']==0 and 'сохранённых расходов пока нет' in empty['answer']
    assert 'никогда' not in empty['answer'] and '€0' not in empty['answer']


def test_no_invented_model_answer(calculations):
    result,_=ask(calculations,'Потратил в сентябрь 2026?',payload(answer='Вы потратили EUR123456'))
    assert result['status']=='INVALID_MODEL_OUTPUT' and result['tool_calls']==0 and '123456' not in json.dumps(result)


def test_provider_and_tool_failure(calculations,monkeypatch):
    provider=Mock();provider.interpret.side_effect=ProviderFailure('PRIVATE SECRET')
    result=ExpenseAssistant(calculations,provider).ask('Расходы за сентябрь 2026?')
    assert result['status']=='PROVIDER_UNAVAILABLE' and 'PRIVATE' not in json.dumps(result)
    monkeypatch.setattr(calculations,'summarize_spending',Mock(side_effect=RuntimeError('db/private/key')))
    result,_=ask(calculations,'Расходы за сентябрь 2026?')
    assert result['status']=='TOOL_ERROR' and result['tool_calls']==1 and 'db/private' not in json.dumps(result)


@pytest.mark.parametrize('field', ['user_id','db_path','SQL','sql','group_by_override','field','currency','include_untrusted'])
def test_tool_rejects_arbitrary_fields(calculations,field):
    dispatcher=ExpenseToolDispatcher(calculations)
    output=dispatcher.execute('spend_summary',{'date_from':'2026-09-01','date_to':'2026-10-01',field:'private-marker'})
    assert not output['ok'] and output['error']=='INVALID_ARGUMENTS'
    assert 'private-marker' not in json.dumps(output)


@pytest.mark.parametrize('tool', ['SELECT * FROM expenses','delete_expense','_read',None,{}])
def test_unknown_tools(calculations,tool):
    assert ExpenseToolDispatcher(calculations).execute(tool,{})['error']=='UNSUPPORTED_TOOL'


@pytest.mark.parametrize('value',[0,21,True,'5'])
def test_tool_limit_bounds(calculations,value):
    output=ExpenseToolDispatcher(calculations).execute('top_expenses',{'date_from':'2026-09-01','date_to':'2026-10-01','limit':value})
    assert not output['ok']


def test_duplicate_json_and_selector_limits(calculations):
    d=ExpenseToolDispatcher(calculations)
    assert not d.execute('spend_summary','{"date_from":"2026-09-01","date_from":"2026-01-01","date_to":"2026-10-01"}')['ok']
    result,_=ask(calculations,'Самые большие расходы за сентябрь 2026',payload('TOP',limit=21))
    assert result['status']=='INVALID_MODEL_OUTPUT'


def test_list_order_page_and_unavailable_amount(calculations,database):
    with sqlite3.connect(database) as c:c.execute("INSERT INTO expenses(id,user_id,date,company,category,amount,filename) VALUES(6,10,'2026-09-30','Broken','other',NULL,'x.jpg')")
    result,_=ask(calculations,'Последние расходы за сентябрь 2026',payload('LIST',limit=2))
    assert [r['expense_id'] for r in result['data']['page']['rows']]==[6,3]
    assert 'PAGE_ONLY' in result['warnings'] and 'сумма не указана' in result['answer']
    assert 'SECRET' not in result['answer']


def test_filtered_list_not_silently_unfiltered(calculations):
    result,_=ask(calculations,'Последние расходы в Aldi за сентябрь 2026',payload('LIST',merchant_phrase='Aldi'))
    assert result['status']=='CLARIFICATION_REQUIRED' and result['tool_calls']==0


def test_model_cannot_invent_filter_or_tool(calculations):
    result,_=ask(calculations,'Потратил за сентябрь 2026?',payload(merchant_phrase='Cafe'))
    assert result['status']=='INVALID_MODEL_OUTPUT'
    result,_=ask(calculations,'Потратил за сентябрь 2026?',payload(tool='list_expenses'))
    assert result['status']=='INVALID_MODEL_OUTPUT'


class CurrencyReader(EvidenceReader):
    def _expense(self,row):
        e=super()._expense(row)
        return replace(e,currency=FieldEvidence({1:'EUR',2:'USD'}[row['id']],'VERIFIED')) if row['id'] in (1,2) else replace(e,currency=FieldEvidence())


def test_mixed_currency_no_combined_total_and_largest_groups(database):
    calc=ExpenseCalculations(CurrencyReader._from_authenticated_user(10,database))
    result,_=ask(calc,'Сколько потратил за сентябрь 2026?')
    assert '0,10 EUR' in result['answer'] and '0,20 USD' in result['answer']
    assert 'без указанной валюты' in result['answer'] and 'без общего' in result['answer']
    assert len(result['data']['totals'])==2 and '12.6' not in result['answer']
    most,_=ask(calc,'На что больше всего за сентябрь 2026?',payload('MOST'))
    assert len(most['data']['groups'])==2


@pytest.fixture
def api_client(database,monkeypatch):
    import api_auth,db,api_expense_assistant as route
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    monkeypatch.setattr(db,'DB_PATH',str(database))
    with db.get_connection() as conn:
        conn.execute('CREATE TABLE users(id INTEGER PRIMARY KEY,email TEXT,name TEXT,primary_currency TEXT)')
        conn.executemany('INSERT INTO users VALUES(?,?,?,?)', [(10,'a@example.test','A','EUR'), (20,'b@example.test','B','EUR')])
        conn.execute('CREATE TABLE IF NOT EXISTS auth_attempts(scope TEXT NOT NULL,identity TEXT NOT NULL,attempted_at REAL NOT NULL)')
    monkeypatch.setattr(api_auth,'resolve_api_token',lambda token:{'A':10,'B':20}.get(token))
    provider=Mock();provider.interpret.return_value=payload()
    factory=Mock(return_value=provider)
    monkeypatch.setattr(route,'create_provider',factory)
    app=FastAPI();app.include_router(route.router)
    with TestClient(app) as client:yield client,factory,provider


def test_http_auth_and_isolation(api_client, monkeypatch):
    # Opaque metadata may contain digits from another user's amount.
    from types import SimpleNamespace
    monkeypatch.setattr("assistant_foundation.expense_assistant.uuid.uuid4",
                        lambda: SimpleNamespace(hex="999" + "a" * 29))
    client,factory,provider=api_client
    question={'message':'Сколько потратил за сентябрь 2026?'}
    assert client.post('/assistant/expenses',json=question).status_code==401
    factory.assert_not_called()
    a=client.post('/assistant/expenses',json=question,headers={'Authorization':'Bearer A'})
    b=client.post('/assistant/expenses',json=question,headers={'Authorization':'Bearer B'})
    assert a.status_code==b.status_code==200
    assert a.json()['data']['totals'][0]['value']=='12.6'
    assert b.json()['data']['totals'][0]['value']=='999.0'
    assert a.json()['request_id'].startswith('999')
    assert a.json()['data']['totals'][0]['expense_ids_sample'] == [1, 2, 3]
    assert b.json()['data']['totals'][0]['expense_ids_sample'] == [5]
    assert '999' not in json.dumps(a.json()['data'])
    assert 'PRIVATE OTHER USER' not in a.json()['answer']
    assert 'secret.jpg' not in a.text and 'secret.jpg' not in b.text
    assert a.json()['schema_version']=='expense-assistant-v1'


@pytest.mark.parametrize('body',[{'message':'x','user_id':20},{'message':''},{'message':5},{'message':'я'*2049}])
def test_http_strict_message(api_client,body):
    client,factory,_=api_client
    assert client.post('/assistant/expenses',json=body,headers={'Authorization':'Bearer A'}).status_code==422
    factory.assert_not_called()


def test_http_provider_failure_and_body_cap(api_client):
    client,factory,provider=api_client
    provider.interpret.side_effect=ProviderFailure('SECRET')
    result=client.post('/assistant/expenses',json={'message':'Сколько потратил за сентябрь 2026?'},headers={'Authorization':'Bearer A'})
    assert result.status_code==503 and result.json()['status']=='PROVIDER_UNAVAILABLE' and 'SECRET' not in result.text
    factory.reset_mock()
    response=client.post('/assistant/expenses',content=b' '*40000,headers={'Authorization':'Bearer A','Content-Type':'application/json'})
    assert response.status_code==413
    factory.assert_not_called()


def test_no_DB_changes(calculations,database):
    before=database.read_bytes()
    ask(calculations,'Потратил за сентябрь 2026?')
    ask(calculations,'На что больше всего за сентябрь 2026?',payload('MOST'))
    assert before==database.read_bytes()


@pytest.mark.parametrize('language,phrase,unknown_word',[('en','September 2026','unknown currency'),('es','septiembre 2026','sin moneda indicada')])
def test_multilingual_answer_preserves_currency(calculations,database,language,phrase,unknown_word):
    with sqlite3.connect(database) as c:c.execute('UPDATE expenses SET currency=NULL,currency_source=NULL')
    result,_=ask(calculations,'Expenses in '+phrase,payload(language=language,first_period={'kind':'MONTH','phrase':phrase}))
    assert result['status']=='ANSWERED' and unknown_word in result['answer']
    assert '€' not in result['answer']


def test_all_ineligible_is_not_zero_spend(calculations,database):
    with sqlite3.connect(database) as c:c.execute('UPDATE expenses SET amount=NULL WHERE user_id=10')
    result,_=ask(calculations,'Самые большие расходы за сентябрь 2026',payload('TOP'))
    assert result['status']=='ANSWERED' and result['data']['summary']['coverage']['expense_count']==3
    assert 'Записи есть' in result['answer'] and '0 EUR' not in result['answer']


def test_cross_period_and_list_mixed_caveat(database):
    calc=ExpenseCalculations(CurrencyReader._from_authenticated_user(10,database))
    dispatcher=ExpenseToolDispatcher(calc)
    listing=dispatcher.execute('list_expenses',{'date_from':'2026-09-01','date_to':'2026-10-01'})
    assert 'NO_COMBINED_TOTAL_OR_CROSS_CURRENCY_RANK' in listing['warnings']
    # Each period has one different currency; comparison still needs the caveat.
    compare=dispatcher.execute('compare_periods',{'first_from':'2026-09-01','first_to':'2026-09-02',
                                                 'second_from':'2026-09-20','second_to':'2026-09-21'})
    assert 'CURRENCY_PERIODS_NOT_COMPARABLE' in compare['warnings']
    assert not compare['result']['changes']


def test_provider_configuration_failure(api_client,monkeypatch):
    import api_expense_assistant as route
    client,_,_=api_client
    monkeypatch.setattr(route,'create_provider',Mock(side_effect=ProviderFailure('PRIVATE CONFIG')))
    response=client.post('/assistant/expenses',json={'message':'Расходы за сентябрь 2026'},headers={'Authorization':'Bearer A'})
    assert response.status_code==503 and 'PRIVATE' not in response.text
