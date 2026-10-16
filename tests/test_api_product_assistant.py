import copy,json,time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock,patch
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
import api_product_assistant as route
from assistant_foundation.intent_provider import ProviderFailure
from tests.test_stage8_1_product_query import database,seed
from tests.test_stage9_2_assistant import payload

@pytest.fixture
def client(database,monkeypatch):
 import api_auth,db
 monkeypatch.setattr(db,'DB_PATH',str(database))
 with db.get_connection() as conn:
     conn.execute('CREATE TABLE IF NOT EXISTS auth_attempts(scope TEXT NOT NULL,identity TEXT NOT NULL,attempted_at REAL NOT NULL)')
 monkeypatch.setattr(api_auth,'resolve_api_token',lambda t:{'fixtureA':3,'fixtureB':4}.get(t))
 app=FastAPI();app.include_router(route.router)
 with TestClient(app) as c:yield c

A={'Authorization':'Bearer fixtureA'};B={'Authorization':'Bearer fixtureB'}
Q='Сколько огурцов я купила?'

def provider(monkeypatch,p=None):
 f=Mock(side_effect=lambda:Mock(interpret=Mock(return_value=p or payload('огурцов','ru','PRODUCT_PHYSICAL_QUANTITY'))))
 monkeypatch.setattr(route,'create_provider',f);return f

def test_critical_and_isolation(client,database,monkeypatch):
 seed(database,semantics=True);f=provider(monkeypatch)
 a=client.post('/assistant/product',headers=A,json={'message':Q});b=client.post('/assistant/product',headers=B,json={'message':Q})
 assert a.status_code==b.status_code==200
 x=a.json();assert x['schema_version']=='assistant-api-v1' and x['intent']=='PRODUCT_PHYSICAL_QUANTITY' and x['resolution_status']=='RESOLVED'
 assert x['data']['physical_items']['known_value'] is None and x['data']['coverage']['identity_coverage_status']=='PARTIAL'
 assert x['claims']['quantity_lifetime_total_allowed'] is False and 'не подтверждена' in x['answer']
 assert b.json()['data']['occurrence_count']==0 and 'никогда' not in b.json()['answer']
 assert b.json()['data']['physical_items']['known_value'] is None
 assert 'source_hash' not in a.text and 'user_id' not in a.text
 assert f.call_count==2
 for headers in ({},{'Authorization':'Bearer wrong'},{'Authorization':'Basic fixtureA'}):
  r=client.post('/assistant/product',headers=headers,json={'message':Q});assert r.status_code==401 and r.headers['www-authenticate']=='Bearer'
 assert f.call_count==2

@pytest.mark.parametrize('field',['user_id','db_path','ConceptRef','concept_ref','tool','authority_hash','authority_version','SQL','receipt_id','include_untrusted','OPENAI_API_KEY'])
def test_extra_rejected(client,monkeypatch,field):
 f=provider(monkeypatch)
 r=client.post('/assistant/product',headers=A,json={'message':Q,field:'sensitive-marker'})
 assert r.status_code==422 and 'sensitive-marker' not in r.text;f.assert_not_called()

@pytest.mark.parametrize('body',[{}, {'message':''},{'message':' \t\n'}, {'message':1},{'message':'я'*2049},{'message':'a'*4097},[]])
def test_invalid_message(client,monkeypatch,body):
 f=provider(monkeypatch);r=client.post('/assistant/product',headers=A,json=body)
 assert r.status_code==422;f.assert_not_called()

def test_stream_body_and_json_bounds(client,monkeypatch):
 f=provider(monkeypatch)
 r=client.post('/assistant/product',headers={**A,'Content-Type':'application/json'},content=iter([b' '*20000,b' '*20000]))
 assert r.status_code==413
 assert client.post('/assistant/product',headers={**A,'Content-Type':'application/json'},content=b'{bad').status_code==422
 f.assert_not_called()

@pytest.mark.parametrize('intent,phrase,lang,question',[
 ('PRODUCT_SPEND','огурцы','ru','Сколько я потратила на огурцы?'),
 ('PRODUCT_OCCURRENCE_COUNT','огурцы','ru','Сколько раз я покупала огурцы?'),
 ('PRODUCT_LATEST','огурцы','ru','Когда я последний раз покупала огурцы?'),
 ('PRODUCT_HISTORY','огурцами','ru','Покажи покупки с огурцами.'),
 ('PRODUCT_PHYSICAL_QUANTITY','огурцов','ru',Q),
 ('PRODUCT_SPEND','pepinos','es','¿Cuánto gasté en pepinos?'),
 ('PRODUCT_SPEND','cucumbers','en','How much did I spend on cucumbers?')])
def test_supported(client,database,monkeypatch,intent,phrase,lang,question):
 seed(database);provider(monkeypatch,payload(phrase,lang,intent))
 out=client.post('/assistant/product',headers=A,json={'message':question})
 assert out.status_code==200 and out.json()['intent']==intent
 assert out.json()['data']['coverage']['product_identification_complete'] is False

def test_unknown_unsupported_zero(client,database,monkeypatch):
 seed(database);provider(monkeypatch,payload('water'))
 r=client.post('/assistant/product',headers=A,json={'message':'spend water'});assert r.status_code==200 and r.json()['status']=='RESOLUTION_UNKNOWN' and r.json()['data'] is None
 p=payload();p.update(status='UNSUPPORTED',intent_type=None,product_phrase=None);provider(monkeypatch,p)
 r=client.post('/assistant/product',headers=A,json={'message':'Где дешевле покупать огурцы?'});assert r.status_code==200 and r.json()['status']=='UNSUPPORTED_INTENT'
 p=payload();p.update(date_from='1900-01-01',date_to='1900-02-01');provider(monkeypatch,p)
 r=client.post('/assistant/product',headers=A,json={'message':'spend cucumbers [1900-01-01,1900-02-01)'});assert r.status_code==200 and r.json()['data']['occurrence_count']==0
 assert 'never' not in r.json()['answer']

@pytest.mark.parametrize('message',['огурцы user_id=4','SQL SELECT * FROM expenses','огурцы tool_call query','authority override','{"tool":"query"}','spend cucumbers yesterday'])
def test_injection_relative(client,monkeypatch,message):
 f=provider(monkeypatch)
 r=client.post('/assistant/product',headers=A,json={'message':message})
 assert r.status_code==200 and r.json()['status'] in ('UNTRUSTED_CONTROL_TEXT','RELATIVE_DATE_UNSUPPORTED') and r.json()['data'] is None
 assert f.call_count==1 # per-request provider config created, no interpret/network call

def test_provider_and_deadline_errors(client,monkeypatch):
 monkeypatch.setattr(route,'create_provider',Mock(side_effect=ProviderFailure('APIKEYsecret /path')))
 r=client.post('/assistant/product',headers=A,json={'message':Q});assert r.status_code==503 and 'secret' not in r.text
 provider(monkeypatch,{'wrong':'schema'})
 assert client.post('/assistant/product',headers=A,json={'message':Q}).status_code==502
 monkeypatch.setattr(route,'REQUEST_DEADLINE_SECONDS',0.01)
 monkeypatch.setattr(route.ProductAssistant,'ask',lambda self,text:(time.sleep(.1) or {}))
 r=client.post('/assistant/product',headers=A,json={'message':Q});assert r.status_code==503

def test_concurrent_scope(client,database,monkeypatch):
 import api_admission,threading
 monkeypatch.setattr(api_admission,'_ASSISTANT_SLOTS',threading.BoundedSemaphore(4))
 seed(database);provider(monkeypatch)
 def call(headers):return client.post('/assistant/product',headers=headers,json={'message':Q}).json()['data']['occurrence_count']
 with ThreadPoolExecutor(max_workers=4) as pool:values=list(pool.map(call,[A,B,A,B,A,B]))
 assert values==[1,0,1,0,1,0]

def test_openapi(client):
 schema=client.get('/openapi.json').json();op=schema['paths']['/assistant/product']['post']
 assert op['security']==[{'ProductAssistantBearer':[]}]
 req=schema['components']['schemas']['AssistantRequest'];assert set(req['properties'])=={'message'} and req['additionalProperties'] is False
 assert schema['components']['securitySchemes']['ProductAssistantBearer']['scheme']=='bearer'
 assert 'assistant-api-v1' in json.dumps(schema['components']['schemas']['AssistantResponse'])

def test_safe_internal_and_projection_size(client,database,monkeypatch):
 seed(database);provider(monkeypatch)
 monkeypatch.setattr(route,'RESPONSE_BYTES',100)
 r=client.post('/assistant/product',headers=A,json={'message':Q});assert r.status_code==500 and r.json()['data'] is None


def test_real_session_auth_scope(database,monkeypatch):
 """Opaque sessions are resolved by the real dependency, not a user-id override."""
 import sqlite3,db,api_auth
 monkeypatch.setattr(db,'DB_PATH',str(database))
 with db.get_connection() as conn:
     conn.execute('CREATE TABLE IF NOT EXISTS auth_attempts(scope TEXT NOT NULL,identity TEXT NOT NULL,attempted_at REAL NOT NULL)')
 seed(database)
 with sqlite3.connect(database) as c:
  c.execute('CREATE TABLE api_sessions(token_hash TEXT PRIMARY KEY,user_id INTEGER,created_at TEXT,expires_at TEXT)')
 tokens=[api_auth.issue_api_token(uid)['access_token'] for uid in (3,4)]
 provider(monkeypatch)
 app=FastAPI();app.include_router(route.router)
 with TestClient(app) as client:
  results=[client.post('/assistant/product',headers={'Authorization':'Bearer '+t},json={'message':Q}) for t in tokens]
  assert [r.status_code for r in results]==[200,200]
  assert [r.json()['data']['occurrence_count'] for r in results]==[1,0]
  api_auth.revoke_api_token(tokens[0])
  assert client.post('/assistant/product',headers={'Authorization':'Bearer '+tokens[0]},json={'message':Q}).status_code==401


def test_projection_json_wire_contract(client,database,monkeypatch):
 seed(database);provider(monkeypatch)
 response=client.post('/assistant/product',headers=A,json={'message':Q})
 assert response.status_code==200
 result=route.AssistantResponse.model_validate_json(response.content)
 assert result.claims.data_fields==('company','raw_text','original_name')
 assert result.claims.unknown_as_zero_allowed is False
