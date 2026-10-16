"""Expense MVP calculations: synthetic scoped DB, no providers/OCR/startup."""
from dataclasses import asdict, replace
from decimal import localcontext
import json
import sqlite3
from unittest.mock import Mock

import pytest

from assistant_foundation.evidence_models import FieldEvidence
from assistant_foundation.evidence_reader import EvidenceReader, EvidenceReadError
from assistant_foundation.expense_calculations import ExpenseCalculations, CalculationError


@pytest.fixture
def database(tmp_path):
    path=tmp_path/'expense.sqlite'
    with sqlite3.connect(path) as c:
        c.execute('''CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,
            company TEXT,category TEXT,amount REAL,filename TEXT)''')
        c.executemany('INSERT INTO expenses VALUES(?,?,?,?,?,?,?)',[
            (1,10,'2026-09-01','Aldi','groceries',0.10,'a.jpg'),
            (2,10,'2026-09-15',' ALDI ','Продукты и супермаркет',0.20,'b.jpg'),
            (3,10,'2026-09-30','Cafe','restaurants',12.30,'manual x'),
            (4,10,'2026-08-15','Aldi','groceries',5,'old.jpg'),
            (5,10,'2026-10-01','Aldi','groceries',100,'new.jpg'),
            (6,20,'2026-09-15','Aldi','groceries',999,'private.jpg'),
        ])
    return path


@pytest.fixture
def reader(database):
    return EvidenceReader._from_authenticated_user(10,database)


@pytest.fixture
def calculations(reader):
    return ExpenseCalculations(reader)


def total(summary,currency=None):
    return next(t for t in summary.totals if t.currency==currency)


def test_total_count_unknown_and_missing_item_persistence(calculations):
    result=calculations.summarize_spending('2026-09-01','2026-10-01')
    bucket=total(result)
    assert bucket.value=='12.6' and bucket.count==3
    assert bucket.currency is None and bucket.currency_state=='UNKNOWN'
    assert bucket.basis=='RECORDED_NOMINAL_AMOUNTS'
    assert bucket.expense_ids_sample==(1,2,3)
    assert result.coverage.expense_count==3
    assert result.coverage.receipt_reference_count==2
    assert result.coverage.money_excluded_records==0
    assert result.coverage.item_completeness=='NOT_ASSESSED' and not result.coverage.complete_history
    assert 'UNKNOWN_CURRENCY_NOMINAL_ONLY' in ' '.join(result.coverage.limitations)
    assert 'EUR' not in json.dumps(asdict(result))


def test_merchant_normalized_exact_not_contains(calculations):
    result=calculations.summarize_spending('2026-09-01','2026-10-01',merchant='  ＡＬＤＩ ')
    assert total(result).value=='0.3' and result.coverage.expense_count==2
    assert calculations.summarize_spending('2026-09-01','2026-10-01',merchant='ald').coverage.expense_count==0


def test_category_existing_alias_and_combined_filter(calculations):
    a=calculations.summarize_spending('2026-09-01','2026-10-01',category='groceries')
    b=calculations.summarize_spending('2026-09-01','2026-10-01',category='Продукты и супермаркет',merchant='Aldi')
    assert total(a).value==total(b).value=='0.3'
    assert a.filters.category==b.filters.category=='groceries'


def test_top_expenses_pagination_and_tie_order(calculations,database):
    with sqlite3.connect(database) as c:c.execute("INSERT INTO expenses VALUES(7,10,'2026-09-30','Cafe','restaurants',12.3,'manual y')")
    first=calculations.top_expenses('2026-09-01','2026-10-01',limit=1)
    rank=first.rankings[0]
    assert rank.rows[0].expense.expense_id==3 and rank.rows[0].rank_within_currency==1
    assert rank.has_more and rank.next_offset==1
    second=calculations.top_expenses('2026-09-01','2026-10-01',limit=1,offset=1)
    assert second.rankings[0].rows[0].expense.expense_id==7
    assert second.rankings[0].rows[0].rank_within_currency==2
    assert first.summary.coverage.money_included_records==4  # full scan, not top-page subtotal
    assert total(first.summary).value=='24.9'


def test_group_merchant_and_category_pagination(calculations):
    grouped=calculations.group_spending('2026-09-01','2026-10-01',group_by='merchant',limit=1)
    assert grouped.total_groups==2 and grouped.has_more and grouped.next_offset==1
    assert grouped.groups[0].key=='aldi' and grouped.groups[0].totals[0].value=='0.3'
    assert total(grouped.summary).value=='12.6'
    second=calculations.group_spending('2026-09-01','2026-10-01',group_by='merchant',limit=1,offset=1)
    assert second.groups[0].key=='cafe' and not second.has_more
    categories=calculations.group_spending('2026-09-01','2026-10-01',group_by='category')
    assert [(r.key,r.totals[0].value) for r in categories.groups]==[('groceries','0.3'),('restaurants','12.3')]


def test_period_compare_nominal_no_percentage(calculations):
    result=calculations.compare_periods('2026-08-01','2026-09-01','2026-09-01','2026-10-01')
    change=result.changes[0]
    assert (change.first_value,change.second_value,change.difference)==('5.0','12.6','7.6')
    assert change.currency_state=='UNKNOWN' and change.change_percent is None
    assert change.percentage_unavailable_reason=='unknown_currency_nominal_only'
    assert result.expense_count_difference==2
    assert result.consistency=='both_periods_in_same_read_snapshot'


def test_cross_user_all_operations(database,calculations):
    other=ExpenseCalculations(EvidenceReader._from_authenticated_user(20,database))
    assert total(other.summarize_spending('2026-09-01','2026-10-01')).value=='999.0'
    outputs=[calculations.summarize_spending('2026-09-01','2026-10-01'),
             calculations.top_expenses('2026-09-01','2026-10-01'),
             calculations.group_spending('2026-09-01','2026-10-01',group_by='merchant'),
             calculations.compare_periods('2026-08-01','2026-09-01','2026-09-01','2026-10-01')]
    for result in outputs:
        text=json.dumps(asdict(result))
        assert '999' not in text and 'private.jpg' not in text and 'user_id' not in text


@pytest.mark.parametrize('start,end',[('2026-09-01','2026-09-01'),('2026-10-01','2026-09-01'),
    ('2026-02-30','2026-03-01'),('20260901','2026-10-01'),('2024-01-01','2026-01-01'),(None,'2026-10-01')])
def test_date_bounds(calculations,start,end):
    with pytest.raises(EvidenceReadError,match='invalid_date_range'):
        calculations.summarize_spending(start,end)


@pytest.mark.parametrize('kwargs',[{'limit':0},{'limit':51},{'limit':True},{'offset':-1},{'offset':10001},{'offset':'1'}])
def test_result_limits(calculations,kwargs):
    with pytest.raises(EvidenceReadError,match='invalid_pagination'):
        calculations.top_expenses('2026-09-01','2026-10-01',**kwargs)
    with pytest.raises(EvidenceReadError,match='invalid_pagination'):
        calculations.group_spending('2026-09-01','2026-10-01',group_by='merchant',**kwargs)


def test_invalid_filters_no_SQL_or_scope(calculations):
    for value in ('',' '*4,False,{'SQL':'select'},'x'*129):
        with pytest.raises(CalculationError,match='invalid_filter'):
            calculations.summarize_spending('2026-09-01','2026-10-01',merchant=value)
    with pytest.raises(CalculationError,match='invalid_group_by'):
        calculations.group_spending('2026-09-01','2026-10-01',group_by='SQL')
    with pytest.raises(TypeError):calculations.summarize_spending('2026-09-01','2026-10-01',user_id=20)
    with pytest.raises(TypeError):calculations.summarize_spending('2026-09-01','2026-10-01',sql='SELECT * FROM expenses')
    with pytest.raises(TypeError):calculations.summarize_spending('2026-09-01','2026-10-01',currency='EUR')


def test_invalid_money_excluded_but_expense_count_remains(database,calculations):
    with sqlite3.connect(database) as c:
        c.executemany('INSERT INTO expenses VALUES(?,?,?,?,?,?,?)',[
            (10,10,'2026-09-20','Aldi','groceries',None,'a.jpg'),
            (11,10,'2026-09-20','Aldi','groceries',float('inf'),'a.jpg'),
            (12,10,'2026-09-20','Aldi','groceries',-3,'a.jpg'),
            (13,10,'2026-09-20','Aldi','groceries','not-a-number','a.jpg'),
            (14,10,'2026-09-20','Aldi','groceries',0,'a.jpg'),
        ])
    result=calculations.summarize_spending('2026-09-01','2026-10-01')
    assert total(result).value=='12.6'
    assert result.coverage.expense_count==8 and result.coverage.money_included_records==4
    assert result.coverage.money_excluded_records==4
    assert {x.reason for x in result.coverage.exclusions}=={'negative_amount_unsupported','amount_not_application_or_verified_record'}
    assert sum(x.count for x in result.coverage.exclusions)==4


def test_invalid_purchase_date_not_counted(database,calculations):
    with sqlite3.connect(database) as c:c.execute("INSERT INTO expenses VALUES(10,10,'2026-09-31','Aldi','groceries',100,'a.jpg')")
    result=calculations.summarize_spending('2026-09-01','2026-10-01')
    assert result.coverage.expense_count==3 and result.coverage.count_excluded_records==1
    assert total(result).value=='12.6'


def test_precision_independent_of_global_decimal_context(database,calculations):
    with sqlite3.connect(database) as c:
        c.execute('DELETE FROM expenses WHERE user_id=10')
        c.executemany('INSERT INTO expenses VALUES(?,?,?,?,?,?,?)',[
            (i,10,'2026-09-20','Aldi','groceries','0.123456789012','a.jpg') for i in range(101,201)])
    with localcontext() as ctx:
        ctx.prec=3
        result=calculations.summarize_spending('2026-09-01','2026-10-01')
    assert total(result).value=='12.345678901200'
    assert len(total(result).expense_ids_sample)==20 and total(result).trace_truncated


class CurrencyEvidenceReader(EvidenceReader):
    """Simulate future backend-verified expense currency, not an LLM override.

    Production reader intentionally keeps legacy schema expense currency UNKNOWN.
    """
    def _expense(self,row):
        expense=super()._expense(row)
        currency={1:'EUR',2:'USD',4:'EUR'}.get(row['id'])
        return replace(expense,currency=FieldEvidence(currency,'VERIFIED',reason='backend_test_evidence')) if currency else expense


def test_mixed_currencies_separate_totals_ranks_groups(database):
    service=ExpenseCalculations(CurrencyEvidenceReader._from_authenticated_user(10,database))
    summary=service.summarize_spending('2026-09-01','2026-10-01')
    assert [(t.currency,t.value) for t in summary.totals]==[('EUR','0.1'),('USD','0.2'),(None,'12.3')]
    ranks=service.top_expenses('2026-09-01','2026-10-01')
    assert [(r.currency,r.rows[0].rank_within_currency) for r in ranks.rankings]==[('EUR',1),('USD',1),(None,1)]
    groups=service.group_spending('2026-09-01','2026-10-01',group_by='merchant')
    assert len(groups.groups[0].totals)==2
    assert not hasattr(summary,'grand_total')


def test_known_currency_comparison_zero_base_and_percentage(database):
    service=ExpenseCalculations(CurrencyEvidenceReader._from_authenticated_user(10,database))
    result=service.compare_periods('2026-08-01','2026-09-01','2026-09-01','2026-10-01')
    eur,usd,unknown=result.changes
    assert eur.currency=='EUR' and eur.difference=='-4.9' and eur.change_percent=='-98.00'
    assert usd.currency=='USD' and usd.first_value=='0' and usd.change_percent is None
    assert usd.percentage_unavailable_reason=='zero_base'
    assert unknown.change_percent is None


def test_parsed_currency_never_upgraded(reader,monkeypatch):
    original=reader._expense
    monkeypatch.setattr(reader,'_expense',lambda row:replace(original(row),currency=FieldEvidence('EUR','PARSED')))
    result=ExpenseCalculations(reader).summarize_spending('2026-09-01','2026-10-01')
    assert len(result.totals)==1 and total(result).currency_state=='UNKNOWN'


def test_unbound_and_unconfirmed_amount_excluded(reader,monkeypatch):
    original=reader._expense
    def project(row):
        e=original(row)
        if e.expense_id==1:return replace(e,provenance=replace(e.provenance,integrity='UNBOUND'))
        if e.expense_id==2:return replace(e,amount=replace(e.amount,status='PARSED'))
        return e
    monkeypatch.setattr(reader,'_expense',project)
    result=ExpenseCalculations(reader).summarize_spending('2026-09-01','2026-10-01')
    assert total(result).value=='12.3'
    assert result.coverage.expense_count==2 and result.coverage.money_excluded_records==2


def test_overflow_fails_not_partial_page(database,calculations,monkeypatch):
    import assistant_foundation.evidence_reader as module
    monkeypatch.setattr(module,'MAX_CALCULATION_RECORDS',2)
    with pytest.raises(EvidenceReadError,match='calculation_record_limit_exceeded'):
        calculations.summarize_spending('2026-09-01','2026-10-01')


def test_comparison_uses_single_snapshot(reader,monkeypatch):
    original=reader._snapshot
    spy=Mock(side_effect=original)
    monkeypatch.setattr(reader,'_snapshot',spy)
    result=ExpenseCalculations(reader).compare_periods('2026-08-01','2026-09-01','2026-09-01','2026-10-01')
    assert spy.call_count==1 and result.first.coverage.expense_count==1


def test_empty_and_repeat_determinism(calculations):
    summary=calculations.summarize_spending('2025-09-01','2025-10-01')
    assert summary.coverage.expense_count==0 and summary.totals==()
    assert summary==calculations.summarize_spending('2025-09-01','2025-10-01')
    assert calculations.top_expenses('2025-09-01','2025-10-01').rankings==()


def test_no_working_mutation_and_output_cap(database,calculations,monkeypatch):
    before=database.read_bytes()
    calculations.summarize_spending('2026-09-01','2026-10-01')
    calculations.compare_periods('2026-08-01','2026-09-01','2026-09-01','2026-10-01')
    assert before==database.read_bytes()
    import assistant_foundation.expense_calculations as module
    monkeypatch.setattr(module,'MAX_OUTPUT_BYTES',10)
    with pytest.raises(CalculationError,match='output_limit_exceeded'):
        calculations.summarize_spending('2026-09-01','2026-10-01')


def test_invalid_confirmed_currency_excluded_not_assumed(reader,monkeypatch):
    original=reader._expense
    monkeypatch.setattr(reader,'_expense',lambda row:replace(original(row),currency=FieldEvidence('not-ISO','VERIFIED')))
    result=ExpenseCalculations(reader).summarize_spending('2026-09-01','2026-10-01')
    assert result.totals==() and result.coverage.expense_count==3
    assert result.coverage.money_excluded_records==3
    assert result.coverage.exclusions[0].reason=='invalid_verified_currency'


def test_bad_second_period_rejected_before_snapshot(reader,monkeypatch):
    spy=Mock(side_effect=AssertionError('snapshot must not open'))
    monkeypatch.setattr(reader,'_snapshot',spy)
    with pytest.raises(EvidenceReadError,match='invalid_date_range'):
        ExpenseCalculations(reader).compare_periods('2026-08-01','2026-09-01','2026-09-01','2026-09-01')
    spy.assert_not_called()


def test_authenticated_calculation_dependency(database,monkeypatch):
    import api_auth,db
    from fastapi import FastAPI,Depends
    from fastapi.testclient import TestClient
    from api_evidence_context import get_expense_calculations
    monkeypatch.setattr(db,'DB_PATH',str(database))
    monkeypatch.setattr(api_auth,'resolve_api_token',lambda token:{'A':10,'B':20}.get(token))
    app=FastAPI()
    @app.get('/summary')
    def route(calculations=Depends(get_expense_calculations)):
        return asdict(calculations.summarize_spending('2026-09-01','2026-10-01'))
    with TestClient(app) as client:
        assert client.get('/summary').status_code==401
        a=client.get('/summary',headers={'Authorization':'Bearer A'}).json()
        b=client.get('/summary',headers={'Authorization':'Bearer B'}).json()
        assert a['totals'][0]['value']=='12.6' and b['totals'][0]['value']=='999.0'


def test_constructor_rejects_unscoped_fake_data_provider():
    with pytest.raises(CalculationError,match='authenticated_evidence_reader_required'):
        ExpenseCalculations(object())
