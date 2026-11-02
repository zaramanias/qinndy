"""Offline beta admission tests: real SQLite counters, fake providers/disk/OCR."""
from collections import namedtuple
from contextlib import closing
from threading import BoundedSemaphore, Event
from unittest.mock import Mock
import json
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
import api_admission as gate
import api_app, api_auth, api_expense_assistant, api_product_assistant, db
from assistant_foundation.intent_provider import ProviderFailure
from tests.test_mobile_ocr import payload

usage=namedtuple('usage','total used free')

@pytest.fixture
def api(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DB_PATH',str(tmp_path/'test.db'))
    monkeypatch.setattr(api_app,'_RECEIPT_STORAGE_ROOT',tmp_path/'users')
    monkeypatch.setattr(gate,'disk_usage',lambda p:usage(100*1024**3,20*1024**3,80*1024**3))
    monkeypatch.setattr(gate,'_ASSISTANT_SLOTS',BoundedSemaphore(2))
    monkeypatch.setattr(gate,'_RECEIPT_SLOT',BoundedSemaphore(1))
    db.init_db()
    with closing(db.get_connection()) as c,c:
        c.execute("INSERT INTO users(id,username,name,password_hash) VALUES(1,'a','A','unused'),(2,'b','B','unused')")
    for uid in (1, 2):
        db.set_account_currency(uid, 'EUR')
    headers={u:{'Authorization':'Bearer '+api_auth.issue_api_token(u)['access_token']} for u in (1,2)}
    provider=Mock();provider.interpret.side_effect=ProviderFailure('no network')
    factory=Mock(return_value=provider)
    monkeypatch.setattr(api_expense_assistant,'create_provider',factory)
    monkeypatch.setattr(api_product_assistant,'create_provider',factory)
    with TestClient(api_app.app) as client:
        yield client,headers,factory,provider,tmp_path


def ask(api,user=1,path='/assistant/expenses',body=None):
    c,h,*_=api
    return c.post(path,headers=h[user],json=body if body is not None else {'message':'Сколько огурцов я купила?' if path=='/assistant/product' else 'Сколько потратил за сентябрь 2026?'})


def prepare(api,index=1,user=1,path='/receipts/prepare-ocr'):
    c,h,*_=api
    kwargs={'data':{'ocr':json.dumps(payload())}} if path.endswith('-ocr') else {}
    return c.post(path,headers=h[user],files={'file':('r.jpg',b'unique-'+str(index).encode(),'image/jpeg')},**kwargs)


def test_assistant_shared_per_user_quota_failures_and_other_user(api,monkeypatch):
    monkeypatch.setattr(gate,'ASSISTANT_USER_LIMIT',2)
    assert ask(api).status_code==503
    assert ask(api,path='/assistant/product').status_code==503
    r=ask(api);assert r.status_code==429 and r.headers['retry-after']=='3600'
    assert api[2].call_count==api[3].interpret.call_count==2
    assert ask(api,user=2).status_code==503
    assert api[2].call_count==3


def test_assistant_global_cap(api,monkeypatch):
    monkeypatch.setattr(gate,'ASSISTANT_GLOBAL_LIMIT',1)
    assert ask(api).status_code==503
    assert ask(api,user=2,path='/assistant/product').status_code==429
    assert api[2].call_count==1

@pytest.mark.parametrize('name',['ASSISTANT_USER_DAILY_LIMIT','ASSISTANT_GLOBAL_DAILY_LIMIT'])
def test_assistant_daily_caps(api,monkeypatch,name):
    monkeypatch.setattr(gate,name,1)
    assert ask(api).status_code==503
    assert ask(api).status_code==429
    assert api[2].call_count==1


def test_assistant_window_recovery(api,monkeypatch):
    monkeypatch.setattr(gate,'ASSISTANT_USER_LIMIT',1)
    clock=[100000.0];monkeypatch.setattr(db.time,'time',lambda:clock[0])
    assert ask(api).status_code==503
    assert ask(api).status_code==429
    clock[0]+=gate.ASSISTANT_WINDOW_SECONDS+1
    assert ask(api).status_code==503
    assert api[2].call_count==2

@pytest.mark.parametrize('path',['/assistant/expenses','/assistant/product'])
def test_quota_db_failure_closed_and_recovery(api,monkeypatch,path):
    original=db.allow_auth_attempt
    monkeypatch.setattr(db,'allow_auth_attempt',Mock(side_effect=RuntimeError('SECRET_SQLITE_PATH')))
    r=ask(api,path=path)
    assert r.status_code==503 and r.headers['retry-after']=='5' and 'SECRET' not in r.text
    api[2].assert_not_called();api[3].interpret.assert_not_called()
    monkeypatch.setattr(db,'allow_auth_attempt',original)
    assert ask(api,path=path).status_code==503
    assert api[2].call_count==1


def test_invalid_and_unauth_do_not_charge_or_call(api):
    c,h,*_=api
    assert c.post('/assistant/expenses',json={'message':'question'}).status_code==401
    assert ask(api,body={'message':'x','user_id':2}).status_code==422
    assert ask(api,body={'message':''}).status_code==422
    api[2].assert_not_called()
    with closing(db.get_connection()) as c:assert c.execute('SELECT count(*) FROM auth_attempts').fetchone()[0]==0


def test_timeout_keeps_actual_worker_slot_until_release(api,monkeypatch):
    monkeypatch.setattr(gate,'_ASSISTANT_SLOTS',BoundedSemaphore(1))
    monkeypatch.setattr(api_product_assistant,'REQUEST_DEADLINE_SECONDS',.03)
    started,release,done=Event(),Event(),Event()
    original=api_product_assistant.ProductAssistant.ask
    original_run=gate.AssistantLease.run
    def run(self,operation):
        try:return original_run(self,operation)
        finally:done.set()
    monkeypatch.setattr(gate.AssistantLease,"run",run)
    def blocked(self,text):
        started.set()
        assert release.wait(3)
        return original(self,text)
    monkeypatch.setattr(api_product_assistant.ProductAssistant,'ask',blocked)
    try:
        assert ask(api,path='/assistant/product').status_code==503
        assert started.is_set()
        r=ask(api)
        assert r.status_code==429 and api[2].call_count==1
    finally:
        release.set();assert done.wait(2)
    assert ask(api).status_code==503
    assert api[2].call_count==2


def test_cancel_before_worker_start_no_late_provider(api):
    lease=gate.admit_assistant(1);operation=Mock()
    lease.cancel_pending()
    with pytest.raises(RuntimeError):lease.run(operation)
    operation.assert_not_called()
    other=gate.admit_assistant(1);other.cancel_pending()


def test_no_waiting_queue_at_assistant_saturation(api):
    a=gate.admit_assistant(1);b=gate.admit_assistant(2)
    try:
        r=ask(api);assert r.status_code==429
        api[2].assert_not_called()
    finally:a.cancel_pending();b.cancel_pending()
    assert ask(api).status_code==503


def test_unique_receipts_quota_before_storage_growth(api,monkeypatch):
    monkeypatch.setattr(gate,'PREPARE_USER_LIMIT',2)
    monkeypatch.setattr('receipt_service.lookup_merchant',Mock(side_effect=AssertionError('no provider')))
    assert prepare(api,1).status_code==201
    assert prepare(api,2).status_code==201
    files=list((api[4]/'users'/'1').glob('*'))
    r=prepare(api,3);assert r.status_code==429 and 'retry-after' in r.headers
    assert list((api[4]/'users'/'1').glob('*'))==files
    assert prepare(api,4,user=2).status_code==201


def test_prepare_global_cap(api,monkeypatch):
    monkeypatch.setattr(gate,'PREPARE_GLOBAL_LIMIT',1)
    assert prepare(api).status_code==201
    assert prepare(api,2,user=2).status_code==429
    assert not (api[4]/'users'/'2').exists()


def test_prepare_default_user_hourly_quota_and_recovery(api,monkeypatch):
    assert gate.PREPARE_USER_LIMIT == 30
    assert gate.PREPARE_WINDOW_SECONDS == 3600
    clock = [100000.0]
    monkeypatch.setattr(db.time, 'time', lambda: clock[0])
    # Isolate admission accounting: no pending receipts or storage writes.
    for _ in range(30):
        gate.charge_receipt(1)
    with pytest.raises(HTTPException) as caught:
        gate.charge_receipt(1)
    assert caught.value.status_code == 429
    assert caught.value.detail == 'Request quota exceeded'
    assert caught.value.headers == {'Retry-After': '3600'}
    clock[0] += gate.PREPARE_WINDOW_SECONDS + 1
    gate.charge_receipt(1)


def test_prepare_default_user_daily_quota(api,monkeypatch):
    assert gate.PREPARE_USER_DAILY_LIMIT == 100
    clock = [100000.0]
    monkeypatch.setattr(db.time, 'time', lambda: clock[0])
    for count in (30, 30, 30, 10):
        for _ in range(count):
            gate.charge_receipt(1)
        clock[0] += gate.PREPARE_WINDOW_SECONDS + 1
    with pytest.raises(HTTPException) as caught:
        gate.charge_receipt(1)
    assert caught.value.status_code == 429
    assert caught.value.headers == {'Retry-After': '86400'}


def test_prepare_default_global_hourly_quota(api,monkeypatch):
    assert gate.PREPARE_GLOBAL_LIMIT == 100
    monkeypatch.setattr(db.time, 'time', lambda: 100000.0)
    for index in range(100):
        gate.charge_receipt(1 + index % 4)
    with pytest.raises(HTTPException) as caught:
        gate.charge_receipt(5)
    assert caught.value.status_code == 429
    assert caught.value.headers == {'Retry-After': '3600'}


def test_prepare_default_global_daily_quota(api,monkeypatch):
    assert gate.PREPARE_GLOBAL_DAILY_LIMIT == 300
    clock = [100000.0]
    monkeypatch.setattr(db.time, 'time', lambda: clock[0])
    for batch in range(3):
        for index in range(100):
            gate.charge_receipt(1 + batch * 4 + index % 4)
        clock[0] += gate.PREPARE_WINDOW_SECONDS + 1
    with pytest.raises(HTTPException) as caught:
        gate.charge_receipt(13)
    assert caught.value.status_code == 429
    assert caught.value.headers == {'Retry-After': '86400'}


def test_default_active_pending_cap_still_five(api):
    assert gate.MAX_ACTIVE_PENDING == 5
    responses = [prepare(api, index) for index in range(5)]
    assert all(response.status_code == 201 for response in responses)
    blocked = prepare(api, 5)
    assert blocked.status_code == 429
    assert blocked.json()['detail'] == 'Too many active pending receipts; confirm or cancel first'
    assert prepare(api, 0).status_code == 409
    pending_id = responses[0].json()['pending_receipt_id']
    assert api[0].delete('/receipts/pending/' + pending_id, headers=api[1][1]).status_code == 200
    assert prepare(api, 5).status_code == 201


def test_active_pending_cap_duplicate_and_cancel_recovery(api,monkeypatch):
    monkeypatch.setattr(gate,'MAX_ACTIVE_PENDING',1)
    first=prepare(api);assert first.status_code==201
    assert prepare(api).status_code==409  # Even when pending cap reached.
    assert prepare(api,2).status_code==429
    pid=first.json()['pending_receipt_id']
    assert api[0].delete('/receipts/pending/'+pid,headers=api[1][2]).status_code==404
    assert api[0].delete('/receipts/pending/'+pid,headers=api[1][1]).status_code==200
    assert prepare(api,2).status_code==201

@pytest.mark.parametrize('low',['bytes','percent','error'])
def test_disk_reject_before_persistence(api,monkeypatch,low):
    def disk(path):
        if low=='error':raise OSError('PRIVATE_PATH')
        if low=='bytes':return usage(2*1024**3,1536*1024**2,512*1024**2)
        return usage(100*1024**3,95*1024**3,5*1024**3)
    monkeypatch.setattr(gate,'disk_usage',disk)
    processor=Mock(side_effect=AssertionError('must reject before processing'))
    monkeypatch.setattr('api_receipt_lifecycle.prepare_api_receipt',processor)
    r=prepare(api);assert r.status_code==503 and 'retry-after' in r.headers and 'PRIVATE' not in r.text
    processor.assert_not_called()
    assert not (api[4]/'users').exists()


def test_prepare_quota_db_failure_closed(api,monkeypatch):
    monkeypatch.setattr(db,'allow_auth_attempt',Mock(side_effect=RuntimeError('secret')))
    assert prepare(api).status_code==503
    assert not (api[4]/'users').exists()


def test_failed_prepare_file_cleanup_and_slot_release(api,monkeypatch):
    from receipt_service import ReceiptParseError
    original=__import__('receipt_service').analyze_ocr_lines
    monkeypatch.setattr('receipt_service.analyze_ocr_lines',Mock(side_effect=ReceiptParseError('private')))
    assert prepare(api).status_code==422
    assert list((api[4]/'users'/'1').glob('*'))==[]
    monkeypatch.setattr('receipt_service.analyze_ocr_lines',original)
    assert prepare(api,2).status_code==201


def test_legacy_prepare_uses_same_storage_gate(api,monkeypatch):
    monkeypatch.setattr('ocr.server_ocr_available',lambda:True)
    monkeypatch.setattr(gate,'PREPARE_USER_LIMIT',1)
    monkeypatch.setattr('receipt_service.recognize_receipt',lambda p:payload()['raw_text'].splitlines())
    assert prepare(api,path='/receipts/prepare').status_code==201
    assert prepare(api,2).status_code==429


def test_prepare_saturation_does_not_queue(api):
    with gate.admit_receipt(1,api[4]/'users',b'held'):
        assert prepare(api).status_code==429
        assert not (api[4]/'users').exists()
    assert prepare(api).status_code==201

@pytest.mark.parametrize('name',['PREPARE_USER_DAILY_LIMIT','PREPARE_GLOBAL_DAILY_LIMIT'])
def test_prepare_daily_caps(api,monkeypatch,name):
    monkeypatch.setattr(gate,name,1)
    assert prepare(api).status_code==201
    assert prepare(api,2).status_code==429
    assert len(list((api[4]/'users'/'1').glob('*')))==1


def test_prepare_window_recovery(api,monkeypatch):
    monkeypatch.setattr(gate,'PREPARE_USER_LIMIT',1)
    clock=[100000.0];monkeypatch.setattr(db.time,'time',lambda:clock[0])
    assert prepare(api).status_code==201
    assert prepare(api,2).status_code==429
    clock[0]+=gate.PREPARE_WINDOW_SECONDS+1
    assert prepare(api,2).status_code==201


def test_pending_expired_and_foreign_rows_do_not_block_owner(api,monkeypatch):
    monkeypatch.setattr(gate,'MAX_ACTIVE_PENDING',1)
    db.create_api_pending_receipt(1,'expired','expired.jpg','expired.jpg','expired-hash','{}','{}','2020-01-01T00:00:00+00:00')
    db.create_api_pending_receipt(2,'foreign','foreign.jpg','foreign.jpg','foreign-hash','{}','{}','2099-01-01T00:00:00+00:00')
    assert prepare(api).status_code==201
    assert db.get_api_pending_receipt(2,'foreign') is not None


def test_prepare_rejections_are_before_raw_body_read(api,monkeypatch):
    monkeypatch.setattr(gate,'PREPARE_USER_LIMIT',1)
    assert prepare(api).status_code==201
    # Invalid multipart isn't parsed on exhausted quota.
    r=api[0].post('/receipts/prepare-ocr',headers={**api[1][1],'Content-Type':'multipart/form-data'},content=b'not multipart')
    assert r.status_code==429


def test_disk_reserves_incoming_image_and_metadata(api,monkeypatch):
    monkeypatch.setattr(gate,'MIN_FREE_DISK_BYTES',100*1024**2)
    monkeypatch.setattr(gate,'MIN_FREE_DISK_PERCENT',1)
    monkeypatch.setattr(gate,'disk_usage',lambda p:usage(1024**3,0,120*1024**2))
    assert prepare(api).status_code==503
    assert not (api[4]/'users').exists()
