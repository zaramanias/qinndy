"""Scoped offline security probes; closed launch gaps use fake providers only."""
from contextlib import closing
from unittest.mock import Mock
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
import db, api_app, api_auth, api_expense_assistant
from assistant_foundation.intent_provider import ProviderFailure

@pytest.fixture
def api(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DB_PATH',str(tmp_path/'test.db'))
    monkeypatch.setattr(api_app,'_RECEIPT_STORAGE_ROOT',tmp_path/'users')
    db.init_db()
    with closing(db.get_connection()) as c,c:
        c.execute("INSERT INTO users(id,username,name,email,password_hash) VALUES(1,'a','A','a@example.test','unused'),(2,'b','B','b@example.test','unused')")
        c.execute("INSERT INTO expenses(id,user_id,date,company,category,amount,filename) VALUES(7,2,'2026-10-01','Private B','home',21.98,'private.jpg')")
    db.set_account_currency(1, 'EUR')
    headers={'Authorization':'Bearer '+api_auth.issue_api_token(1)['access_token']}
    with TestClient(api_app.app,raise_server_exceptions=False) as client:
        yield client,headers

@pytest.mark.parametrize('header',['','Bearer','Bearer ','Basic fake','Bearer fake token','Bearer invalid'])
def test_missing_malformed_bearer_cannot_read_expenses(api,header):
    c,_=api
    r=c.get('/expenses',headers={'Authorization':header})
    assert r.status_code==401
    assert 'Private B' not in r.text


def test_guess_foreign_expense_cannot_edit_delete_or_download(api):
    c,h=api
    for r in [c.patch('/expenses/7',headers=h,json={'merchant':'attacker'}),c.delete('/expenses/7',headers=h),c.get('/expenses/7/receipt',headers=h)]:
        assert r.status_code==404
        assert 'Private B' not in r.text
    assert db.get_user_expense(2,7)['company']=='Private B'


def test_sql_like_merchant_is_data_not_code(api):
    c,h=api
    marker="shop'); DROP TABLE users; --"
    r=c.post('/expenses',headers=h,json={'merchant':marker,'category':'home','total':1,'date':'2026-10-01'})
    assert r.status_code==201,r.text
    assert db.get_user_by_id(2) is not None


def test_unexpected_provider_exception_safe_to_client(api,monkeypatch):
    c,h=api
    def fail():raise RuntimeError('PRIVATE_SECRET_PATH')
    monkeypatch.setattr(api_expense_assistant,'create_provider',fail)
    r=c.post('/assistant/expenses',headers=h,json={'message':'Сколько потратил за сентябрь 2026?'})
    assert r.status_code==502
    assert 'PRIVATE_SECRET_PATH' not in r.text

def test_p0_assistant_request_quota(api,monkeypatch):
    c,h=api
    factory=Mock(side_effect=ProviderFailure('fake, no network'))
    monkeypatch.setattr(api_expense_assistant,'create_provider',factory)
    statuses=[c.post('/assistant/expenses',headers=h,json={'message':'Сколько потратил за сентябрь 2026?'}).status_code for _ in range(14)]
    assert 429 in statuses

def test_p1_login_validation_does_not_echo_password(api):
    c,_=api
    r=c.post('/auth/login',json={'password':'PRIVATE_PASSWORD_MARKER'})
    assert r.status_code==422
    assert 'PRIVATE_PASSWORD_MARKER' not in r.text


def test_private_runtime_and_static_paths_not_routes(api):
    c,h=api
    for path in ['/database.db','/storage/users/2/private.jpg','/backups','/.env','/diagnostics','/auth/email/assets/database.db']:
        assert c.get(path,headers=h).status_code==404


def test_deeply_nested_ocr_rejected_without_processing(api,monkeypatch):
    c,h=api
    def forbidden(*a,**k):raise AssertionError('Rejected OCR must not invoke receipt processing')
    monkeypatch.setattr('api_receipt_lifecycle.prepare_api_receipt',forbidden)
    raw='['*10000+'0'+']'*10000
    r=c.post('/receipts/prepare-ocr',headers=h,data={'ocr':raw},files={'file':('r.jpg',b'image','image/jpeg')})
    assert r.status_code==422
    assert 'AssertionError' not in r.text
