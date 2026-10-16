"""Account erasure using only temporary DB/storage and disabled mail workers."""
from contextlib import closing
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock
import sqlite3
import pytest
from fastapi.testclient import TestClient
from fastapi import HTTPException
import api_app, api_account_service as service, api_auth, db, email_outbox, merchant_memory


@pytest.fixture
def account(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DB_PATH',str(tmp_path/'database.db'))
    root=tmp_path/'storage/users';root.mkdir(parents=True)
    monkeypatch.setattr(api_app,'_RECEIPT_STORAGE_ROOT',root)
    monkeypatch.setattr(email_outbox.MailWorker,'start',lambda self:None)
    monkeypatch.setattr(service.AccountCleanupWorker,'start',lambda self:None)
    monkeypatch.setattr(service.AccountCleanupWorker,'stop',lambda self:None)
    db.init_db()
    password=db.hash_password('safe-test-password')
    with closing(db.get_connection()) as c,c:
        c.executescript((Path(__file__).parents[1]/'assistant_foundation/schema.sql').read_text())
        c.executescript((Path(__file__).parents[1]/'assistant_foundation/identity_schema.sql').read_text())
        c.execute("INSERT INTO assistant_products VALUES(1,'shared product')")
        c.execute("INSERT INTO assistant_product_aliases VALUES('alias',1,'en','shared')")
        for uid in (1,2):
            email=f'u{uid}@example.com'
            c.execute('INSERT INTO users(id,username,email,name,password_hash) VALUES(?,?,?,?,?)',(uid,email,email,'Test',password))
            c.execute("INSERT INTO expenses(id,user_id,date,company,category,amount,filename) VALUES(?,?,'2026-10-11','Store','home',10,'receipt.jpg')",(uid,uid))
            c.execute('INSERT INTO expense_feedback(user_id,expense_id) VALUES(?,?)',(uid,uid))
            c.execute("INSERT INTO user_sessions VALUES(?,?,'fp',0,9999999999)",(f'session{uid}',uid))
            c.execute('INSERT INTO cookie_tickets VALUES(?,?,9999999999)',(f'cookie{uid}',f'session{uid}'))
            c.execute('INSERT INTO password_reset_codes(user_id,code_hash,expires_at) VALUES(?,?,9999999999)',(uid,'hash'))
            c.execute("INSERT INTO api_pending_receipts(id,user_id,filename,relative_path,file_hash,prediction_json,analysis_json,created_at,expires_at) VALUES(?,?,'pending.jpg','pending.jpg',?,'{}','{}','now','future')",(f'pending{uid}',uid,f'hash{uid}'))
            c.execute("INSERT INTO assistant_receipt_items(id,expense_id,ordinal,raw_text,extractor_version) VALUES(?,?,1,'private item','test')",(uid,uid))
            c.execute("INSERT INTO assistant_receipt_sources(expense_id,source_json,source_hash) VALUES(?,'{}','hash')",(uid,))
            c.execute("INSERT INTO assistant_receipt_coverage VALUES(?,'partial','hash','test')",(uid,))
            c.execute("INSERT INTO assistant_parse_runs(expense_id,parser_version,result_json) VALUES(?,'test','{}')",(uid,))
            c.execute("INSERT INTO assistant_item_quantities VALUES(?,'test','{}')",(uid,))
            c.execute("INSERT INTO occurrence_concept_identity(item_id,identity_kind,namespace,registry_version,concept_id,identity_ref,alias_id,normalization_source,status,authority_manifest_hash,registry_hash,review_hash,decision_id,source_hash,evidence_json,verification_hash) VALUES(?,'concept','registry_concept:stage7a','v','c','registry_concept:stage7a:v:c','a','alias_match','confirmed',?,?,?,'d',?,'{}',?)",(uid,*(['a'*64]*5)))
            c.execute("INSERT INTO registration_challenges(id,email,code_hash,created_at,expires_at,resend_after,completed_user_id) VALUES(?,?,'hash','now','future','now',?)",(f'reg{uid}',email,uid))
            c.execute("INSERT INTO password_reset_challenges(id,email,user_id,code_hash,created_at,expires_at) VALUES(?,?,?,'hash','now','future')",(f'reset{uid}',email,uid))
            c.execute('INSERT INTO welcome_deliveries VALUES(?,1)',(uid,))
            for kind,challenge in [('registration',f'reg{uid}'),('reset',f'reset{uid}')]:
                c.execute("INSERT INTO email_links VALUES(?,?,?,'hash',9999999999)",(f'{kind}{uid}',kind,challenge))
                c.execute("INSERT INTO email_outbox(id,kind,challenge_id,payload,expires_at,available_at) VALUES(?,?,?,'encrypted',9999999999,0)",(f'{kind}/{uid}',kind,challenge))
            c.execute("INSERT INTO email_outbox(id,kind,user_id,payload,expires_at,available_at) VALUES(?,'welcome',?,'encrypted',9999999999,0)",(f'welcome/{uid}',uid))
            (root/str(uid)).mkdir()
            for name in ('receipt.jpg','pending.jpg','orphan.jpg'):(root/str(uid)/name).write_bytes(b'private image')
        c.execute("INSERT INTO auth_attempts VALUES('api_login','u1@example.com',9999999999)")
    memory=tmp_path/'merchant_memory.db';merchant_memory.init_memory(memory)
    with sqlite3.connect(memory) as c:
        for scope,uid,name in [('personal',1,'a'),('personal',2,'b'),('global',None,'shared')]:
            c.execute("INSERT INTO merchant_rules(scope,user_id,match_name,normalized_name,canonical_name,category,source) VALUES(?,?,?,?,?,'home','test')",(scope,uid,name,name,name))
    headers={uid:{'Authorization':'Bearer '+api_auth.issue_api_token(uid)['access_token']} for uid in (1,2)}
    with TestClient(api_app.app) as client:
        yield client,headers,root,tmp_path


def counts():
    with closing(db.get_connection()) as c:
        tables=[r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {table:c.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] for table in tables}


def test_delete_self_all_surfaces_other_user_shared_and_retries(account):
    client,h,root,tmp=account
    assert client.delete('/auth/account').status_code==401
    assert client.delete('/auth/account?user_id=2',headers=h[1]).status_code==422
    assert client.request('DELETE','/auth/account',headers=h[1],json={'user_id':2}).status_code==422
    r=client.delete('/auth/account',headers=h[1])
    assert r.json()=={'status':'ok','account_deleted':True,'cleanup_pending':False}
    for table in ('users','expenses','expense_feedback','api_pending_receipts','api_sessions','user_sessions',
                  'cookie_tickets','password_reset_codes','registration_challenges','password_reset_challenges',
                  'welcome_deliveries','assistant_receipt_items','assistant_receipt_sources','assistant_receipt_coverage',
                  'assistant_parse_runs','assistant_item_quantities','occurrence_concept_identity'):
        assert counts()[table]==1,table
    assert counts()['email_links']==2 and counts()['email_outbox']==3
    assert counts()['assistant_products']==counts()['assistant_product_aliases']==counts()['auth_attempts']==1
    assert not (root/'1').exists()
    assert (root/'2/receipt.jpg').read_bytes()==b'private image'
    with sqlite3.connect(tmp/'merchant_memory.db') as c:
        assert c.execute('SELECT scope,user_id FROM merchant_rules ORDER BY id').fetchall()==[('personal',2),('global',None)]
    assert client.get('/auth/me',headers=h[1]).status_code==401
    assert client.delete('/auth/account',headers=h[1]).status_code==401
    assert client.get('/auth/me',headers=h[2]).status_code==200
    assert client.post('/auth/login',json={'email':'u1@example.com','password':'safe-test-password'}).status_code==401
    with closing(db.get_connection()) as c:assert c.execute('PRAGMA foreign_key_check').fetchall()==[]


def test_db_failure_rolls_back_identity_and_all_business_data(account):
    client,h,root,tmp=account;before=counts()
    with closing(db.get_connection()) as c,c:
        c.execute("CREATE TRIGGER block_delete BEFORE DELETE ON users BEGIN SELECT RAISE(ABORT,'SECRET /path'); END;")
    r=client.delete('/auth/account',headers=h[1])
    assert r.status_code==503 and 'SECRET' not in r.text
    assert counts()==before and (root/'1/receipt.jpg').exists()
    assert client.get('/auth/me',headers=h[1]).status_code==200
    service.cleanup_deletions(root)
    assert not list((tmp/'.account-deletions').glob('*.json'))
    assert (root/'1/receipt.jpg').exists()


def test_filesystem_failure_revokes_account_durable_retry(account,monkeypatch):
    client,h,root,tmp=account
    with monkeypatch.context() as m:
        m.setattr(service,'_erase_files',Mock(side_effect=OSError('SECRET /path')))
        r=client.delete('/auth/account',headers=h[1])
    assert r.json()=={'status':'ok','account_deleted':True,'cleanup_pending':True}
    assert client.get('/auth/me',headers=h[1]).status_code==401
    assert (tmp/'.account-deletions/1.json').read_bytes()==b'{}'
    assert (root/'1').exists()
    service.cleanup_deletions(root)
    assert not (root/'1').exists() and not (tmp/'.account-deletions/1.json').exists()
    assert (root/'2/receipt.jpg').exists()


def test_malicious_stored_path_and_nested_symlink_never_touch_other_user(account):
    client,h,root,tmp=account
    outside=tmp/'outside.jpg';outside.write_bytes(b'preserve')
    (root/'1/linked-directory').symlink_to(root/'2',target_is_directory=True)
    (root/'1/linked-file').symlink_to(outside)
    with closing(db.get_connection()) as c,c:
        c.execute("UPDATE expenses SET filename='../../../outside.jpg' WHERE user_id=1")
        c.execute("UPDATE api_pending_receipts SET relative_path='../2/receipt.jpg' WHERE user_id=1")
    assert client.delete('/auth/account',headers=h[1]).json()['cleanup_pending'] is False
    assert outside.read_bytes()==b'preserve' and (root/'2/receipt.jpg').exists()


def test_user_root_symlink_only_unlinked(account):
    client,h,root,tmp=account
    service._erase_files(1,root)
    (root/'1').symlink_to(root/'2',target_is_directory=True)
    assert client.delete('/auth/account',headers=h[1]).json()['cleanup_pending'] is False
    assert (root/'2/receipt.jpg').exists() and not (root/'1').is_symlink()


@pytest.mark.parametrize('busy',['confirming','cancelling','sending'])
def test_active_receipt_or_email_prevents_partial_deletion(account,busy):
    client,h,root,tmp=account
    with closing(db.get_connection()) as c,c:
        if busy=='sending':c.execute("UPDATE email_outbox SET state='sending' WHERE id='welcome/1'")
        else:c.execute('UPDATE api_pending_receipts SET state=? WHERE user_id=1',(busy,))
    before=counts()
    r=client.delete('/auth/account',headers=h[1])
    assert r.status_code==409 and r.headers['retry-after']=='5'
    assert counts()==before and (root/'1/receipt.jpg').exists()


def test_prepare_slot_busy_preserves_account(account):
    from api_admission import _RECEIPT_SLOT
    client,h,root,tmp=account
    assert _RECEIPT_SLOT.acquire(blocking=False)
    try:assert client.delete('/auth/account',headers=h[1]).status_code==409
    finally:_RECEIPT_SLOT.release()
    assert client.get('/auth/me',headers=h[1]).status_code==200


def test_concurrent_delete_no_double_erasure(account):
    client,h,root,tmp=account
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda _:client.delete('/auth/account',headers=h[1]).status_code,range(2)))
    assert sorted(results)[0]==200 and sorted(results)[1] in (401,409)
    assert counts()['users']==1 and (root/'2/receipt.jpg').exists()


def test_secondary_memory_failure_durable_retry_preserves_global(account,monkeypatch):
    client,h,root,tmp=account
    with monkeypatch.context() as m:
        m.setattr(service,'_erase_personal_memory',Mock(side_effect=sqlite3.OperationalError('busy')))
        assert client.delete('/auth/account',headers=h[1]).json()['cleanup_pending'] is True
    service.cleanup_deletions(root)
    with sqlite3.connect(tmp/'merchant_memory.db') as c:
        assert c.execute('SELECT count(*) FROM merchant_rules WHERE user_id=1').fetchone()[0]==0
        assert c.execute("SELECT count(*) FROM merchant_rules WHERE scope='global'").fetchone()[0]==1


def test_email_match_never_erases_challenges_completed_owned_by_other_user(account):
    client,h,root,tmp=account
    with closing(db.get_connection()) as c,c:
        c.execute("UPDATE registration_challenges SET email='old@example.com' WHERE completed_user_id=1")
        c.execute("UPDATE registration_challenges SET email='u1@example.com' WHERE completed_user_id=2")
        c.execute("UPDATE password_reset_challenges SET email='old@example.com' WHERE user_id=1")
        c.execute("UPDATE password_reset_challenges SET email='u1@example.com' WHERE user_id=2")
    assert client.delete('/auth/account',headers=h[1]).status_code==200
    with closing(db.get_connection()) as c:
        assert c.execute("SELECT count(*) FROM registration_challenges WHERE completed_user_id=2").fetchone()[0]==1
        assert c.execute("SELECT count(*) FROM password_reset_challenges WHERE user_id=2").fetchone()[0]==1
        assert c.execute("SELECT count(*) FROM email_links WHERE challenge_id IN ('reg2','reset2')").fetchone()[0]==2


def test_optional_assistant_tables_absent_still_deletes(account):
    client,h,root,tmp=account
    with closing(db.get_connection()) as c,c:
        for table in ('occurrence_concept_identity','assistant_item_quantities','assistant_receipt_items',
                      'assistant_receipt_sources','assistant_receipt_coverage','assistant_parse_runs',
                      'assistant_product_aliases','assistant_products'):
            c.execute(f'DROP TABLE {table}')
    assert client.delete('/auth/account',headers=h[1]).json()['account_deleted'] is True
    assert client.get('/auth/me',headers=h[2]).status_code==200


def test_cleanup_marker_symlink_cannot_trigger_erase(account):
    client,h,root,tmp=account
    queue=service._queue_root()
    outside=tmp/'outside';outside.write_bytes(b'keep')
    (queue/'1.json').symlink_to(outside)
    r=client.delete('/auth/account',headers=h[1])
    assert r.status_code==503
    assert outside.read_bytes()==b'keep' and (root/'1/receipt.jpg').exists()
    assert client.get('/auth/me',headers=h[1]).status_code==200


def test_cleanup_tick_is_bounded_and_existing_user_intent_does_not_erase(account):
    client,h,root,tmp=account
    queue=service._queue_root()
    (queue/'1.json').write_bytes(b'{}')
    for uid in range(100,112):(queue/f'{uid}.json').write_bytes(b'{}')
    service.cleanup_deletions(root)
    assert len(list(queue.glob('*.json')))==3
    assert (root/'1/receipt.jpg').exists() and (root/'2/receipt.jpg').exists()
    service.cleanup_deletions(root)
    assert not list(queue.glob('*.json'))


def test_cleanup_worker_runs_startup_tick_and_stops(monkeypatch,tmp_path):
    from threading import Event
    started=Event()
    monkeypatch.setattr(service,'cleanup_deletions',lambda root:started.set())
    worker=service.AccountCleanupWorker(tmp_path)
    worker.start()
    try:assert started.wait(2)
    finally:worker.stop()
    assert not worker.thread.is_alive()
