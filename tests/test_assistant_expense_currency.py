"""Persisted account snapshots, legacy NULL, API isolation, and independent items."""
from contextlib import closing
from datetime import date
from functools import partial
import json
import sqlite3
from unittest.mock import Mock

import pytest
import db
from assistant_foundation.currency_policy import denomination, expense_denomination
from assistant_foundation.evidence_models import FieldEvidence
from assistant_foundation.evidence_reader import EvidenceReader
from assistant_foundation.expense_calculations import ExpenseCalculations
from assistant_foundation.expense_assistant import ExpenseAssistant
from tests.test_account_currency import account_db, client, headers
from tests.test_assistant_beta_queries import path as item_path, ask as item_ask
from tests.test_expense_assistant_mvp import payload

TODAY = date(2026, 10, 15)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv('QINNDY_DEFAULT_CURRENCY', 'EUR')
    monkeypatch.setattr('assistant_foundation.intent_provider.urlopen', Mock(side_effect=AssertionError('no network')))


def seed(currency, amount=10, *, uid=1, day='2026-10-15', merchant='Synthetic Shop', category='groceries'):
    with closing(db.get_connection()) as c, c:
        return c.execute('''INSERT INTO expenses(user_id,date,company,category,amount,filename,currency,currency_source)
            VALUES(?,?,?,?,?,?,?,?)''', (uid,day,merchant,category,amount,'manual synthetic',currency,
            'ACCOUNT_PRIMARY' if currency else None)).lastrowid


def calc(uid=1):
    return ExpenseCalculations(EvidenceReader._from_authenticated_user(uid, db.DB_PATH))


def ask(text='сколько я потратил сегодня?', selection=None):
    provider=Mock()
    provider.interpret.side_effect=AssertionError('deterministic path must not call provider') if selection is None else [selection]
    out=ExpenseAssistant(calc(),provider,today=TODAY).ask(text)
    if selection is None:provider.interpret.assert_not_called()
    assert out['status']=='ANSWERED',out
    assert '€' not in out['answer']
    return out


@pytest.mark.parametrize('currency', ['EUR', 'GBP', 'PLN'])
def test_real_snapshot_total_and_application_provenance(account_db, currency):
    db.set_account_currency(1,currency)
    eid=db.add_expense(1,'2026-10-15','Synthetic Shop','groceries',12.5,'manual synthetic')
    field=calc()._reader.get_expense(eid).currency
    assert (field.value,field.status,field.stored_status)==(currency,'APPLICATION_RECORD','ACCOUNT_PRIMARY')
    assert 'not_ocr_verified' in field.reason
    result=ask()
    total=result['data']['totals'][0]
    assert (total['currency'],total['value'],total['currency_state'],total['currency_source'])==(currency,'12.5','APPLICATION_RECORD','ACCOUNT_PRIMARY')
    assert f'12,50 {currency}' in result['answer']
    assert total['currency_state']!='VERIFIED'


@pytest.mark.parametrize('configured', ['EUR', 'GBP', 'invalid'])
def test_legacy_unknown_not_relabelled_by_account_or_env(account_db,monkeypatch,configured):
    db.set_account_currency(1,'EUR')
    seed(None,999)
    monkeypatch.setenv('QINNDY_DEFAULT_CURRENCY',configured)
    before=account_db.read_bytes()
    result=ask()
    assert not result['data']['totals']
    assert result['data']['coverage']['money_excluded_records']==1
    assert 'UNKNOWN_CURRENCY_EXCLUDED' in result['warnings']
    assert 'без указанной валюты' in result['answer']
    assert '999' not in result['answer'] and 'EUR' not in result['answer']
    assert before==account_db.read_bytes()


def test_known_subtotal_excludes_unknown_with_notice_and_machine_coverage(account_db):
    seed('GBP',10);seed(None,999);seed(None,1000)
    result=ask()
    assert [(t['currency'],t['value']) for t in result['data']['totals']]==[('GBP','10.0')]
    cov=result['data']['coverage']
    assert (cov['money_included_records'],cov['money_excluded_records'],cov['expense_count'])==(1,2,3)
    assert cov['exclusions'][0]['reason']=='unknown_expense_currency'
    assert '10,00 GBP' in result['answer'] and 'итоги: 2.' in result['answer']
    assert '1999' not in result['answer']


def test_mixed_totals_are_separate_and_no_combined_total(account_db):
    seed('EUR',10);seed('GBP',20)
    result=ask()
    assert [(t['currency'],t['value']) for t in result['data']['totals']]==[('EUR','10.0'),('GBP','20.0')]
    assert '10,00 EUR' in result['answer'] and '20,00 GBP' in result['answer']
    assert '30,00' not in result['answer']
    assert 'без общего итога' in result['answer']
    assert 'NO_COMBINED_TOTAL_OR_CROSS_CURRENCY_RANK' in result['warnings']


@pytest.mark.parametrize('query', ['сколько я потратил в Synthetic Shop сегодня?', 'сколько я потратил на еду сегодня?'])
def test_filtered_currency_policy_and_foreign_user_isolation(account_db,query):
    seed('GBP',10);seed(None,999)
    seed('EUR',100,merchant='Other Shop',category='transport')
    seed('EUR',9999,uid=2)
    result=ask(query)
    assert [(t['currency'],t['value']) for t in result['data']['totals']]==[('GBP','10.0')]
    assert result['data']['coverage']['money_excluded_records']==1
    assert '9999' not in json.dumps(result)


@pytest.mark.parametrize('second,unknown,comparable', [('EUR',False,True),('GBP',False,False),('EUR',True,False),(None,False,False)])
def test_comparison_currency_safety(account_db,second,unknown,comparable):
    seed('EUR',10,day='2026-09-15')
    seed(second,30)
    if unknown:seed(None,999)
    result=ask('насколько больше я потратил в этом месяце чем в прошлом')
    if comparable:
        change=result['data']['changes'][0]
        assert (change['currency'],change['difference'],change['currency_state'])==('EUR','20.0','APPLICATION_RECORD')
        assert '20,00 EUR' in result['answer']
    else:
        assert not result['data']['changes']
        assert 'CURRENCY_PERIODS_NOT_COMPARABLE' in result['warnings']
        assert 'денежная разница не рассчитана' in result['answer']


@pytest.mark.parametrize('intent', ['TOP','MOST','GROUP','LIST'])
def test_all_expense_tools_use_snapshot_not_configured_default(account_db,intent):
    seed('GBP',10);seed(None,999)
    control=payload(intent,first_period={'kind':'TODAY','phrase':'сегодня'})
    result=ask('Расходы сегодня',control)
    assert 'configured_default' not in json.dumps(result)
    if intent=='LIST':
        denominations=result['data']['denominations']
        assert {t['currency_state'] for t in denominations}=={'APPLICATION_RECORD','UNKNOWN'}
        assert 'GBP' in result['answer'] and 'без указанной валюты' in result['answer']
    else:
        summary=result['data']['summary']
        assert [(t['currency'],t['value']) for t in summary['totals']]==[('GBP','10.0')]
        assert summary['coverage']['money_excluded_records']==1
        assert '999' not in result['answer']


def test_api_uses_authenticated_scope_and_does_not_create_provider(client,monkeypatch):
    import api_expense_assistant as route
    db.set_account_currency(1, 'EUR')
    seed('GBP',10);seed(None,999);seed('EUR',9999,uid=2)
    create=Mock(side_effect=AssertionError('no real provider'))
    monkeypatch.setattr(route,'create_provider',create)
    monkeypatch.setattr(route,'ExpenseAssistant',partial(ExpenseAssistant,today=TODAY))
    result=client.post('/assistant/expenses?user_id=2',json={'message':'сколько я потратил сегодня?'},headers=headers())
    assert result.status_code==200
    body=result.json()
    assert [(t['currency'],t['value']) for t in body['data']['totals']]==[('GBP','10.0')]
    assert '9999' not in result.text
    assert body['data']['coverage']['money_excluded_records']==1
    create.assert_not_called()


def test_verified_item_currency_remains_independent_from_account_snapshot(item_path,monkeypatch):
    # The fixture contains only invented persisted OCR; change expense snapshots,
    # never the item verification evidence, to prove they are independent.
    with sqlite3.connect(item_path) as c:
        c.execute("UPDATE expenses SET currency='GBP',currency_source='ACCOUNT_PRIMARY'")
    monkeypatch.setenv('QINNDY_DEFAULT_CURRENCY','CHF')
    result,provider=item_ask(item_path,'сколько я потратил на молоко?')
    assert result['status']=='ANSWERED'
    assert result['data']['totals'][0]['currency']=='EUR'
    assert result['data']['totals'][0]['currency_state']=='VERIFIED'
    assert result['data']['totals'][0]['currency_source']=='verified_evidence'
    assert 'GBP' not in result['answer'] and 'CHF' not in result['answer']
    provider.interpret.assert_not_called()


def test_default_policy_only_remains_for_isolated_item_legacy_usage(monkeypatch):
    monkeypatch.setenv('QINNDY_DEFAULT_CURRENCY','EUR')
    assert denomination(FieldEvidence())==('EUR','CONFIGURED_DEFAULT','configured_default')
    assert expense_denomination(FieldEvidence())==(None,'UNKNOWN','unknown')
    assert expense_denomination(FieldEvidence('GBP','APPLICATION_RECORD','ACCOUNT_PRIMARY'))==('GBP','APPLICATION_RECORD','ACCOUNT_PRIMARY')


def test_actual_empty_period_is_zero_without_inventing_currency(account_db):
    seed('GBP',10)
    result=ask('насколько больше я потратил в этом месяце чем в прошлом')
    change=result['data']['changes'][0]
    assert (change['currency'],change['first_value'],change['difference'])==('GBP','0','10.0')
    assert change['change_percent'] is None and change['percentage_unavailable_reason']=='zero_base'
    assert result['data']['first']['totals']==()


def test_matching_mixed_periods_compare_each_currency_separately(account_db):
    seed('EUR',10,day='2026-09-15');seed('GBP',20,day='2026-09-15')
    seed('EUR',30);seed('GBP',50)
    result=ask('насколько больше я потратил в этом месяце чем в прошлом')
    assert [(c['currency'],c['difference']) for c in result['data']['changes']]==[('EUR','20.0'),('GBP','30.0')]
    assert '20,00 EUR' in result['answer'] and '30,00 GBP' in result['answer']
    assert '50,00' not in result['answer'] and 'без общего итога' in result['answer']


def test_untrusted_snapshot_source_fails_closed(account_db):
    seed('EUR',10)
    with closing(db.get_connection()) as c,c:
        c.execute("UPDATE expenses SET currency_source='unsupported'")
    result=ask()
    assert not result['data']['totals']
    assert result['data']['coverage']['money_excluded_records']==1


@pytest.mark.parametrize('value', ['ZZZ', 'eur', 'EUR ', None, 123])
def test_invalid_application_currency_preserves_error_contract(value):
    with pytest.raises(ValueError, match='^invalid_expense_currency$'):
        expense_denomination(FieldEvidence(value,'APPLICATION_RECORD','ACCOUNT_PRIMARY'))


def test_unsupported_persisted_application_currency_excluded(account_db):
    seed('ZZZ',10)
    result=ask()
    assert not result['data']['totals']
    coverage=result['data']['coverage']
    assert coverage['money_excluded_records']==1
    assert coverage['exclusions'][0]['reason']=='invalid_application_currency'
    assert 'ZZZ' not in result['answer']
