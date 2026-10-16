"""P1 public ingress/auth checks: local temporary SQLite, no mail/provider network."""
from contextlib import closing
from unittest.mock import Mock
import asyncio
import json
import pytest
from fastapi.testclient import TestClient
import api_app, db, email_outbox
from api_ingress import IngressLimits


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DB_PATH',str(tmp_path/'test.db'))
    monkeypatch.setattr(email_outbox.MailWorker,'start',lambda self:None)
    db.init_db()
    with closing(db.get_connection()) as c,c:
        c.execute("INSERT INTO users(id,username,email,name,password_hash) VALUES(1,'known','known@example.com','Test','unused')")
    monkeypatch.setattr(email_outbox,'prepare',Mock(return_value=None))
    # Null delivery prevents queue IO; API challenge persistence still exercised.
    with TestClient(api_app.app) as c:
        yield c


def login(client,email='unknown@example.com',**kwargs):
    return client.post('/auth/login',json={'email':email,'password':'private-password'},**kwargs)


@pytest.mark.parametrize('scope',['SOURCE_BURST','GLOBAL','SOURCE_DAILY','GLOBAL_DAILY'])
def test_login_source_global_caps_count_success(client,monkeypatch,scope):
    monkeypatch.setenv('QINNDY_AUTH_LOGIN_'+scope+'_LIMIT','1')
    auth=Mock(return_value={'id':1,'password_hash':'unused'})
    monkeypatch.setattr(db,'authenticate_api_email_credentials',auth)
    assert login(client).status_code==200
    rejected=login(client,'other@example.com')
    assert rejected.status_code==429 and int(rejected.headers['retry-after'])>0
    assert auth.call_count==1


def test_login_normalized_account_and_unknown_non_enumeration(client,monkeypatch):
    assert login(client,'known@example.com').status_code==401
    assert login(client,'unknown@example.com').json()=={'detail':'Invalid email or password'}
    monkeypatch.setenv('QINNDY_AUTH_LOGIN_ACCOUNT_BURST_LIMIT','1')
    assert login(client,'fresh@example.com').status_code==401
    assert login(client,' FRESH@EXAMPLE.COM ').status_code==429


@pytest.mark.parametrize('path',['/auth/register/start','/auth/password-reset/start'])
def test_start_existing_unknown_same_shape_cooldown_no_extra_mail(client,path):
    results=[]
    for email in ('known@example.com','unknown@example.com'):
        response=client.post(path,json={'email':email})
        assert response.status_code==200
        results.append({k:type(v) for k,v in response.json().items()})
        repeated=client.post(path,json={'email':email})
        assert repeated.status_code==429 and 'retry-after' in repeated.headers
    assert results[0]==results[1]
    assert email_outbox.prepare.call_count==(1 if 'register' in path else 2)


@pytest.mark.parametrize('scope',['SOURCE_BURST','GLOBAL','SOURCE_DAILY','GLOBAL_DAILY'])
def test_send_source_global_cap_before_mail(client,monkeypatch,scope):
    monkeypatch.setenv('QINNDY_AUTH_SEND_'+scope+'_LIMIT','1')
    assert client.post('/auth/password-reset/start',json={'email':'one@example.com'}).status_code==200
    assert client.post('/auth/register/start',json={'email':'two@example.com'}).status_code==429
    assert email_outbox.prepare.call_count==1


@pytest.mark.parametrize('path,body',[
    ('/auth/login',{'email':'known@example.com','password':'SECRET_CANARY'}),
    ('/auth/password-reset/start',{'email':'known@example.com'}),
    ('/auth/register/start',{'email':'new@example.com'}),
    ('/auth/email/reset',{'token':'a'*43,'password':'SECRET_CANARY'}),
    ('/auth/register/verify',{'challenge_id':'unknown','code':'123456','name':'Test','password':'SECRET_CANARY'}),
])
def test_admission_db_failure_closed_no_auth_mail(client,monkeypatch,path,body):
    monkeypatch.setattr(db,'allow_auth_attempt',Mock(side_effect=OSError('SECRET_CANARY /private/path')))
    auth=Mock();monkeypatch.setattr(db,'authenticate_api_email_credentials',auth)
    r=client.post(path,json=body)
    assert r.status_code==503 and r.headers['retry-after']=='5'
    assert 'SECRET_CANARY' not in r.text and '/private' not in r.text
    auth.assert_not_called();email_outbox.prepare.assert_not_called()


def test_account_admission_db_failure_before_mail(client,monkeypatch):
    real=db.allow_auth_attempt
    def admission(scope,*args):
        if '_account_' in scope: raise OSError('secret')
        return real(scope,*args)
    monkeypatch.setattr(db,'allow_auth_attempt',admission)
    assert client.post('/auth/password-reset/start',json={'email':'known@example.com'}).status_code==503
    email_outbox.prepare.assert_not_called()


def test_malformed_login_redaction_and_forwarded_spoof_cannot_bypass(client,monkeypatch):
    r=client.post('/auth/login',json={'email':{},'password':'SECRET_CANARY'})
    assert r.status_code==422 and 'SECRET_CANARY' not in r.text
    monkeypatch.setenv('QINNDY_AUTH_LOGIN_SOURCE_BURST_LIMIT','2')
    assert login(client,headers={'X-Forwarded-For':'1.2.3.4'}).status_code==401
    # Malformed request consumed the first source slot as well.
    r=login(client,'other@example.com',headers={'X-Forwarded-For':'5.6.7.8','CF-Connecting-IP':'9.9.9.9'})
    assert r.status_code==429


@pytest.mark.parametrize('path',['/auth/login','/expenses','/expenses/1','/auth/email/reset'])
def test_oversized_json_before_endpoint(client,monkeypatch,path):
    work=Mock();monkeypatch.setattr(db,'authenticate_api_email_credentials',work)
    method=client.patch if path=='/expenses/1' else client.post
    r=method(path,content=b'x'*(64*1024+1),headers={'Content-Type':'application/json'})
    assert r.status_code==413
    work.assert_not_called();email_outbox.prepare.assert_not_called()


@pytest.mark.parametrize('mime',['text/plain','application/octet-stream','application/x-www-form-urlencoded'])
def test_unsupported_mime(client,mime):
    assert client.post('/auth/login',content=b'password=secret',headers={'Content-Type':mime}).status_code==415
    email_outbox.prepare.assert_not_called()


def test_chunked_limit_no_content_length_before_work():
    called=[];messages=[]
    async def endpoint(scope,receive,send):called.append(True)
    chunks=iter([{'type':'http.request','body':b'x'*40000,'more_body':True},
                 {'type':'http.request','body':b'x'*40000,'more_body':False}])
    async def receive():return next(chunks)
    async def send(message):messages.append(message)
    scope={'type':'http','method':'POST','path':'/expenses','headers':[(b'content-type',b'application/json')]}
    asyncio.run(IngressLimits(endpoint)(scope,receive,send))
    assert messages[0]['status']==413 and not called


def test_multipart_declared_limit_and_mime(client):
    r=client.post('/receipts/prepare-ocr',content=b'',headers={'Content-Type':'multipart/form-data; boundary=test','Content-Length':str(21*1024*1024+1)})
    assert r.status_code==413
    assert client.post('/receipts/prepare',json={}).status_code==415


def test_untrusted_proxy_headers_ignored_and_trusted_chain_uses_rightmost_peer():
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    clients=[]
    async def endpoint(scope,receive,send):clients.append(scope['client'][0])
    async def noop(*args):pass
    proxy=ProxyHeadersMiddleware(endpoint,trusted_hosts='127.0.0.1')
    for peer in ('203.0.113.7','127.0.0.1'):
        scope={'type':'http','scheme':'http','client':(peer,1),
               'headers':[(b'x-forwarded-for',b'198.51.100.99, 203.0.113.7')]}
        asyncio.run(proxy(scope,noop,noop))
    assert clients==['203.0.113.7','203.0.113.7']


def test_image_unsupported_mime_rejects_before_parser(client,monkeypatch,tmp_path):
    import api_auth, api_receipt_lifecycle
    from tests.test_mobile_ocr import payload
    token=api_auth.issue_api_token(1)['access_token']
    parser=Mock();monkeypatch.setattr(api_receipt_lifecycle,'prepare_api_receipt',parser)
    r=client.post('/receipts/prepare-ocr',headers={'Authorization':'Bearer '+token},
                  data={'ocr':json.dumps(payload())},files={'file':('r.jpg',b'fake','image/x-unknown')})
    assert r.status_code==415
    parser.assert_not_called()


def test_login_source_window_recovery(client,monkeypatch):
    monkeypatch.setenv('QINNDY_AUTH_LOGIN_SOURCE_BURST_LIMIT','1')
    clock=[100000.0];monkeypatch.setattr(db.time,'time',lambda:clock[0])
    assert login(client,'a@example.com').status_code==401
    assert login(client,'b@example.com').status_code==429
    clock[0]+=61
    assert login(client,'b@example.com').status_code==401


@pytest.mark.parametrize('kind,email,path',[
    ('LOGIN','known@example.com','/auth/login'),
    ('RESET','unknown@example.com','/auth/password-reset/start'),
    ('REGISTRATION','unknown@example.com','/auth/register/start'),
])
def test_account_daily_limit(client,monkeypatch,kind,email,path):
    monkeypatch.setenv('QINNDY_AUTH_'+kind+'_ACCOUNT_DAILY_LIMIT','1')
    body={'email':email}
    if kind=='LOGIN':body['password']='private'
    assert client.post(path,json=body).status_code in (200,401)
    with monkeypatch.context() as m:
        # Move past cooldown but remain within the daily window.
        with closing(db.get_connection()) as c:
            last=c.execute('SELECT max(attempted_at) FROM auth_attempts').fetchone()[0]
        m.setattr(db.time,'time',lambda:last+61)
        r=client.post(path,json=body)
    assert r.status_code==429 and r.headers['retry-after']=='86400'


def test_source_ipv6_prefix_and_missing_peer_fail_safe(monkeypatch):
    from starlette.requests import Request
    from api_auth import admit_public_auth
    calls=[]
    def quota(scope,identity,*rest):calls.append((scope,identity));return True
    monkeypatch.setattr(db,'allow_auth_attempt',quota)
    for peer in ('2001:db8::1','2001:db8::2','2001:db8:1::1',None,'spoof-hostname'):
        request=Request({'type':'http','path':'/auth/login','headers':[],
                         'client':(peer,1) if peer else None})
        admit_public_auth(request)
    identities=[identity for scope,identity in calls if scope.endswith('source_burst')]
    assert identities[0]==identities[1] and identities[1]!=identities[2]
    assert identities[3]==identities[4]
